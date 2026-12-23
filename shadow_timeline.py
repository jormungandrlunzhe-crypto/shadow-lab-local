"""Locate timeline controls by their visible Chinese labels, not discovery slots."""
import io
import logging
from pathlib import Path
import subprocess

LABELS = {"TIME_000ta": "维持", "TIME_000tb": "回溯"}


def locate(image):
    # White text with a black outline can disappear against the board in raw OCR.
    for cutoff in (225, 175, None):
        sample = image if cutoff is None else image.convert("L").point(
            lambda p: 0 if p > cutoff else 255)
        boxes = read_words(sample)
        try:
            return centers(boxes)
        except ValueError:
            if cutoff is None:
                raise


def read_words(image):
    stream = io.BytesIO()
    image.convert("RGB").save(stream, format="PNG")
    try:
        result = subprocess.run([str(Path(__file__).with_name("timeline_ocr.exe"))],
                                input=stream.getvalue(), capture_output=True, timeout=5,
                                creationflags=subprocess.CREATE_NO_WINDOW, check=True)
    except subprocess.SubprocessError as exc:
        raise ValueError("回溯按钮识别不可用") from exc
    boxes = []
    for line in result.stdout.decode("utf8").splitlines():
        x,y,w,h,text = line.split(" ",4)
        boxes.append((int(x),int(y),int(w),int(h),text))
    return boxes


def centers(boxes):
    found = {key: [] for key in LABELS}
    for x,y,w,h,text in boxes:
        for key, prefix in LABELS.items():
            if text in (prefix, prefix+"时间线"):
                found[key].append((x+w//2,y+h//2))
            elif text == prefix[0]:
                for a,b,c,d,other in boxes:
                    if (other.startswith(prefix[1]) and x < a <= x+w+h
                            and abs(b+d/2-y-h/2) < h*.55):
                        right = a+c
                        for suffix in "时间线":
                            matches = [p+width for p,q,width,height,ch in boxes
                                       if ch == suffix and right-h*.3 <= p <= right+h*.6
                                       and abs(q+height/2-y-h/2) < h*.55]
                            if len(matches) != 1:
                                break
                            right = matches[0]
                        found[key].append(((x+right)//2,(y+b+h)//2))
    pairs = [(a,b) for a in found["TIME_000ta"] for b in found["TIME_000tb"]
             if (abs(a[1]-b[1]) <= max(20,abs(a[0]-b[0])*.16) and abs(a[0]-b[0])>45)
             or (abs(a[0]-b[0]) <= 25 and abs(a[1]-b[1])>45)]
    if len(pairs) != 1:
        raise ValueError("等待两个时间线按钮清晰显示")
    return dict(zip(LABELS, pairs[0]))


def timeline_point(bounds, card):
    from PIL import ImageGrab
    x,y,w,h = bounds
    image = ImageGrab.grab((x,y,x+w,y+h), all_screens=True)
    points = locate(image)
    logging.getLogger("shadow").info("timeline buttons client=%sx%s points=%s", w,h,points)
    return points[card]
