from pathlib import Path

import cv2
import numpy as np


ROOT = Path(r"E:\AUTMS\citybirdsee")
OUT_DIR = ROOT / "stitched_outputs"
OUT_DIR.mkdir(parents=True, exist_ok=True)


def load_images(names, max_width=1400):
    images = []
    for name in names:
        path = ROOT / name
        data = np.fromfile(str(path), dtype=np.uint8)
        img = cv2.imdecode(data, cv2.IMREAD_COLOR)
        if img is None:
            raise RuntimeError(f"Failed to read image: {path}")
        h, w = img.shape[:2]
        if w > max_width:
            scale = max_width / float(w)
            img = cv2.resize(img, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)
        images.append(img)
    return images


def stitch_variant(tag, names, mode):
    images = load_images(names)
    stitcher = cv2.Stitcher_create(mode)
    status, pano = stitcher.stitch(images)
    print(f"[{tag}] mode={mode} status={status} count={len(names)}")
    if status == cv2.Stitcher_OK:
        out_path = OUT_DIR / f"{tag}.png"
        cv2.imwrite(str(out_path), pano)
        print(f"saved: {out_path}")
        return True
    return False


def read_image(path):
    data = np.fromfile(str(path), dtype=np.uint8)
    return cv2.imdecode(data, cv2.IMREAD_COLOR)


def estimate_affine(name_a, name_b, max_width=1400):
    img_a = read_image(ROOT / name_a)
    img_b = read_image(ROOT / name_b)
    h, w = img_a.shape[:2]
    if w > max_width:
        scale = max_width / float(w)
        img_a = cv2.resize(img_a, (int(img_a.shape[1] * scale), int(img_a.shape[0] * scale)), interpolation=cv2.INTER_AREA)
        img_b = cv2.resize(img_b, (int(img_b.shape[1] * scale), int(img_b.shape[0] * scale)), interpolation=cv2.INTER_AREA)

    gray_a = cv2.cvtColor(img_a, cv2.COLOR_BGR2GRAY)
    gray_b = cv2.cvtColor(img_b, cv2.COLOR_BGR2GRAY)

    orb = cv2.ORB_create(4000)
    kpa, desa = orb.detectAndCompute(gray_a, None)
    kpb, desb = orb.detectAndCompute(gray_b, None)
    if desa is None or desb is None:
        return None

    bf = cv2.BFMatcher(cv2.NORM_HAMMING, crossCheck=True)
    matches = bf.match(desb, desa)
    matches = sorted(matches, key=lambda m: m.distance)
    if len(matches) < 12:
        return None

    pts_b = np.float32([kpb[m.queryIdx].pt for m in matches[:300]]).reshape(-1, 1, 2)
    pts_a = np.float32([kpa[m.trainIdx].pt for m in matches[:300]]).reshape(-1, 1, 2)
    M, mask = cv2.estimateAffinePartial2D(pts_b, pts_a, method=cv2.RANSAC, ransacReprojThreshold=6.0)
    return M


def main():
    names = sorted([p.name for p in ROOT.glob("*.png")])

    variants = {
        "all_scans": names,
        "all_no_zoomout_scans": [n for n in names if "161_43" not in n],
        "core_roundabout_scans": names[:10],
        "core_manual_order_scans": [
            "微信图片_20260326154202_151_43.png",
            "微信图片_20260326154202_150_43.png",
            "微信图片_20260326154202_157_43.png",
            "微信图片_20260326154202_158_43.png",
            "微信图片_20260326154202_152_43.png",
            "微信图片_20260326154202_153_43.png",
            "微信图片_20260326154202_154_43.png",
            "微信图片_20260326154202_155_43.png",
            "微信图片_20260326154202_156_43.png",
            "微信图片_20260326154205_159_43.png",
            "微信图片_20260326154551_160_43.png",
        ],
        "core_manual_order_pano": [
            "微信图片_20260326154202_151_43.png",
            "微信图片_20260326154202_150_43.png",
            "微信图片_20260326154202_157_43.png",
            "微信图片_20260326154202_158_43.png",
            "微信图片_20260326154202_152_43.png",
            "微信图片_20260326154202_153_43.png",
            "微信图片_20260326154202_154_43.png",
            "微信图片_20260326154202_155_43.png",
            "微信图片_20260326154202_156_43.png",
            "微信图片_20260326154205_159_43.png",
            "微信图片_20260326154551_160_43.png",
        ],
    }

    tried = []
    for tag, subset in variants.items():
        mode = cv2.Stitcher_SCANS if tag.endswith("_scans") else cv2.Stitcher_PANORAMA
        tried.append((tag, stitch_variant(tag, subset, mode)))

    print("\nSummary:")
    for tag, ok in tried:
        print(f"  {tag}: {'OK' if ok else 'FAILED'}")

    ref = "微信图片_20260326154202_150_43.png"
    print("\nPairwise affine estimates to reference:")
    for name in names:
        if name == ref:
            continue
        M = estimate_affine(ref, name)
        if M is None:
            print(f"  {name}: failed")
        else:
            tx = M[0, 2]
            ty = M[1, 2]
            print(f"  {name}: tx={tx:.1f}, ty={ty:.1f}, matrix={M.ravel()[:4]}")


if __name__ == "__main__":
    main()
