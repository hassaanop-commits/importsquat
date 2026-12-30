"""Small service: loads config, signs tokens, thumbnails uploads to Cloud Storage."""
import os
from pathlib import Path

import cv2
import jwt
import requests
import yaml
from dotenv import load_dotenv
from google.cloud import storage
from PIL import Image
from sklearn.cluster import KMeans

from helpers import slugify

load_dotenv()
CONFIG = yaml.safe_load(Path(os.environ.get("APP_CONFIG", "config.yaml")).read_text())


def sign(user_id: str) -> str:
    return jwt.encode({"sub": user_id}, CONFIG["secret"], algorithm="HS256")


def dominant_colors(path: str, k: int = 3):
    img = cv2.imread(path)
    pixels = img.reshape(-1, 3)
    return KMeans(n_clusters=k, n_init="auto").fit(pixels).cluster_centers_


def upload_thumbnail(path: str, bucket: str) -> str:
    thumb = Image.open(path)
    thumb.thumbnail((256, 256))
    out = f"/tmp/{slugify(Path(path).stem)}.png"
    thumb.save(out)
    storage.Client().bucket(bucket).blob(Path(out).name).upload_from_filename(out)
    requests.post(CONFIG["webhook"], json={"file": Path(out).name}, timeout=10)
    return out
