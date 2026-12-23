import unittest
from pathlib import Path

@unittest.skipUnless((Path(__file__).resolve().parents[1] / "timeline_ocr.exe").exists(), "Run build-ocr.bat first")
class TimelineScreen(unittest.TestCase):
    def test_full_size_labels(self):
        from PIL import Image, ImageDraw, ImageFont
        from shadow_timeline import locate
        for labels in (("维持时间线","回溯时间线"),("回溯","维持"),("维持时间线","")):
            image = Image.new("RGB",(2560,1600),"#1d1b1c")
            draw = ImageDraw.Draw(image)
            for x,label in zip((930,1630),labels):
                draw.rounded_rectangle((x-175,700,x+175,807),32,fill="#764836",outline="#ffdd77",width=7)
                draw.text((x,754),label,anchor="mm",font=ImageFont.truetype("msyhbd.ttc",43),
                          fill="white",stroke_width=2,stroke_fill="black")
            if not labels[1]:
                with self.assertRaises(ValueError):
                    locate(image)
                continue
            positions = locate(image)
            for key,name in (("TIME_000ta","维持"),("TIME_000tb","回溯")):
                x,y = positions[key]
                self.assertLess(abs(x-(930 if labels[0].startswith(name) else 1630)),10)
                self.assertLess(abs(y-754),10)
