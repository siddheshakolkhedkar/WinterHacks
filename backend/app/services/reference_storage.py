from dataclasses import dataclass
from functools import cached_property, lru_cache
from io import BytesIO
from struct import error as StructError
from typing import BinaryIO
from uuid import UUID

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from fastapi import HTTPException
from PIL import Image, UnidentifiedImageError

from app.config import Settings, get_settings

MAX_UPLOAD_BYTES = 5 * 1024 * 1024
MAX_IMAGE_PIXELS = 25_000_000
PRESIGNED_SECONDS = 15 * 60
FORMATS = {"JPEG": ("image/jpeg", "jpg"), "PNG": ("image/png", "png"), "WEBP": ("image/webp", "webp")}


@dataclass(frozen=True)
class ReferenceImage:
    data: bytes
    content_type: str
    extension: str


def read_reference_image(stream: BinaryIO, content_type: str | None) -> ReferenceImage:
    data = stream.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "Reference photos must be 5 MB or smaller.")
    try:
        with Image.open(BytesIO(data), formats=list(FORMATS)) as image:
            detected_format = image.format
            expected_type, extension = FORMATS[detected_format]
            if expected_type != (content_type or "").lower():
                raise HTTPException(415, "The declared content type does not match the image.")
            if image.width * image.height > MAX_IMAGE_PIXELS or getattr(image, "is_animated", False):
                raise HTTPException(422, "Use a still image with no more than 25 million pixels.")
            image.verify()
        with Image.open(BytesIO(data), formats=[detected_format]) as decoded:
            decoded.load()
    except Image.DecompressionBombError:
        raise HTTPException(422, "The image dimensions are too large.") from None
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError, EOFError, OverflowError, StructError):
        raise HTTPException(415, "Upload a valid JPEG, PNG, or WebP image.") from None
    return ReferenceImage(data, expected_type, extension)


class ReferenceStorage:
    def __init__(self, settings: Settings):
        self.settings = settings

    @cached_property
    def client(self):
        access = self.settings.aws_access_key_id
        secret = self.settings.aws_secret_access_key
        token = self.settings.aws_session_token
        if not self.settings.aws_region or not self.settings.s3_bucket_name or bool(access) != bool(secret) or (token and not access):
            raise HTTPException(503, "Reference photo storage is not configured.")
        credentials = {}
        if access and secret:
            credentials = {
                "aws_access_key_id": access.get_secret_value(),
                "aws_secret_access_key": secret.get_secret_value(),
                "aws_session_token": token.get_secret_value() if token else None,
            }
        region = self.settings.aws_region
        return boto3.client(
            "s3",
            region_name=region,
            endpoint_url=f"https://s3.{region}.amazonaws.com",
            config=Config(signature_version="s3v4", s3={"addressing_style": "virtual"}),
            **credentials,
        )

    def key(self, patient_id: UUID, medicine_id: UUID, image_id: UUID, extension: str) -> str:
        return f"patients/{patient_id}/medicines/{medicine_id}/images/{image_id}.{extension}"

    def upload(self, key: str, image: ReferenceImage) -> None:
        try:
            self.client.put_object(
                Bucket=self.settings.s3_bucket_name, Key=key, Body=image.data, ContentType=image.content_type,
                CacheControl="private, no-store",
            )
        except (BotoCoreError, ClientError):
            raise HTTPException(503, "Could not upload the reference photo.") from None

    def presign(self, key: str) -> str:
        try:
            return self.client.generate_presigned_url(
                "get_object", Params={"Bucket": self.settings.s3_bucket_name, "Key": key},
                ExpiresIn=PRESIGNED_SECONDS, HttpMethod="GET",
            )
        except (BotoCoreError, ClientError):
            raise HTTPException(503, "Could not open the reference photo.") from None

    def delete(self, key: str) -> None:
        try:
            self.client.delete_object(Bucket=self.settings.s3_bucket_name, Key=key)
        except (BotoCoreError, ClientError):
            raise HTTPException(503, "Could not delete the reference photo.") from None


@lru_cache
def get_reference_storage() -> ReferenceStorage:
    return ReferenceStorage(get_settings())
