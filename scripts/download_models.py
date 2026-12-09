"""Download the face models (permissive licences) into models/ and verify them.
YuNet (MIT) detects faces, SFace (Apache-2.0) makes the 128-number templates."""
import hashlib
import sys
import urllib.request
from pathlib import Path

BASE = "https://github.com/opencv/opencv_zoo/raw/main/models"
FILES = {
    "yunet.onnx": f"{BASE}/face_detection_yunet/face_detection_yunet_2023mar.onnx",
    "sface.onnx": f"{BASE}/face_recognition_sface/face_recognition_sface_2021dec.onnx",
}
MIN_SIZE = {"yunet.onnx": 100_000, "sface.onnx": 30_000_000}


def main():
    out = Path(__file__).resolve().parent.parent / "models"
    out.mkdir(exist_ok=True)
    for name, url in FILES.items():
        dest = out / name
        if dest.exists() and dest.stat().st_size >= MIN_SIZE[name]:
            print(f"ok      {name}")
            continue
        print(f"fetching {name} ...")
        urllib.request.urlretrieve(url, dest)
        if dest.stat().st_size < MIN_SIZE[name]:
            dest.unlink()
            sys.exit(f"{name} looks truncated; check your connection")
        print(f"saved   {name} sha256={hashlib.sha256(dest.read_bytes()).hexdigest()[:16]}")


if __name__ == "__main__":
    main()
