from pathlib import Path

from fastapi import UploadFile


class FileTooLarge(Exception):
    pass


CHUNK_SIZE = 1024 * 1024


async def save_upload(
    upload: UploadFile,
    *,
    upload_dir: Path,
    job_id: str,
    max_mb: int,
) -> Path:
    upload_dir = upload_dir.resolve()
    upload_dir.mkdir(parents=True, exist_ok=True)
    ext = Path(upload.filename or "").suffix.lower() or ".xlsx"
    final_path = upload_dir / f"{job_id}{ext}"
    tmp_path = upload_dir / f".tmp.{job_id}{ext}"
    limit = max_mb * 1024 * 1024
    total = 0

    try:
        with tmp_path.open("wb") as dst:
            while True:
                chunk = await upload.read(CHUNK_SIZE)
                if not chunk:
                    break
                total += len(chunk)
                if total > limit:
                    raise FileTooLarge(f"upload exceeds {max_mb} MB")
                dst.write(chunk)
        tmp_path.replace(final_path)
        return final_path
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise
