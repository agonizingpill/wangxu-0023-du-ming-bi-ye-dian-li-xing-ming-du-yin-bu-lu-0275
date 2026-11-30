"""Validate integer PCM without executing media codecs or external converters."""
import base64
import binascii
from hashlib import sha256
from io import BytesIO
import wave

from core.errors import DomainError


def decode(payload):
    try:
        data = base64.b64decode(payload, validate=True)
        if len(data) > 1_000_000:
            raise DomainError(422, "WAV clip exceeds the one-megabyte limit")
        with wave.open(BytesIO(data), "rb") as stream:
            if stream.getnchannels() != 1 or stream.getsampwidth() != 2 or stream.getframerate() not in (16000, 24000):
                raise DomainError(422, "Expected 16-bit mono WAV at 16 or 24 kHz")
            samples = stream.getnframes()
            duration = (1000 * samples) // stream.getframerate()
            if not 120 <= duration <= 12_000:
                raise DomainError(422, "Recording must run from 120 ms through 12 seconds")
            if len(stream.readframes(samples)) != 2 * samples:
                raise DomainError(422, "WAV frame content is truncated")
    except (binascii.Error, EOFError, ValueError, wave.Error):
        raise DomainError(422, "Recording is not a complete base64 PCM WAV") from None
    return data, sha256(data).hexdigest(), duration
