"""폰·탭이 못 그리는 그림(EMF·WMF·WDP)을 이 PC(윈도 GDI+)에서 PNG 로 — 서버 POST /v1/metafile 이 부른다(11-29).

캐시 = PC brain-source 와 같은 자리(%LOCALAPPDATA%\\brain-source\\metafile-cache\\<원본 sha1>.png).
PC 가 먼저 연 그림은 그 PNG 를 그대로 주고, 없으면 같은 변환(숨은 PowerShell · 창 없음)으로 만들어 둔다.
변환 대본은 brain-source src/media/metafile.ts 의 PS 와 같다(긴 변 최대 2000px · 3배까지 · 흰 바탕 · WDP 는 WIC).

    py -3 metafile.py <그림.emf> <out.png>      # 손으로 시험
"""
import base64
import hashlib
import os
import subprocess
import sys
import threading

MAX = 16 * 2 ** 20                     # 그림 한 장 상한
EXTS = ('emf', 'wmf', 'wdp')
TIMEOUT = 60
_lock = threading.Lock()               # 변환 한 번에 하나(PowerShell·GDI+ 메모리)
NOWIN = getattr(subprocess, 'CREATE_NO_WINDOW', 0)


def cache_dir():
    base = os.environ.get('LOCALAPPDATA') or os.path.join(os.path.expanduser('~'), 'AppData', 'Local')
    d = os.path.join(base, 'brain-source', 'metafile-cache')
    os.makedirs(d, exist_ok=True)
    return d


def _ps(src, dst):
    s, d = src.replace("'", "''"), dst.replace("'", "''")
    return f"""
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Drawing
try {{ $img = [System.Drawing.Image]::FromFile('{s}') }} catch {{
  Add-Type -AssemblyName PresentationCore, WindowsBase
  $fs=[IO.File]::OpenRead('{s}'); $dc=[Windows.Media.Imaging.BitmapDecoder]::Create($fs,'PreservePixelFormat','OnLoad'); $fs.Close()
  $e=New-Object Windows.Media.Imaging.PngBitmapEncoder; $e.Frames.Add($dc.Frames[0]); $o=[IO.File]::Create('{d}'); $e.Save($o); $o.Close(); exit 0 }}
$w=[double]$img.Width; $h=[double]$img.Height
$sc=[Math]::Min(3.0, 2000/[Math]::Max([Math]::Max($w,$h),1))
$bmp = New-Object System.Drawing.Bitmap([int][Math]::Max(1,$w*$sc),[int][Math]::Max(1,$h*$sc))
$g=[System.Drawing.Graphics]::FromImage($bmp); $g.Clear([System.Drawing.Color]::White)
$g.SmoothingMode='AntiAlias'; $g.InterpolationMode='HighQualityBicubic'; $g.TextRenderingHint='AntiAliasGridFit'
$g.DrawImage($img,0,0,$bmp.Width,$bmp.Height); $g.Dispose(); $img.Dispose()
$bmp.Save('{d}',[System.Drawing.Imaging.ImageFormat]::Png); $bmp.Dispose()
"""


def to_png(raw, ext):
    """그림 바이트 → (PNG 바이트, 캐시에 있었나) · 못 바꾸면 RuntimeError · 형식·크기가 틀리면 ValueError"""
    ext = (ext or '').lower()
    if ext not in EXTS:
        raise ValueError('형식이 잘못됨')
    if not raw or len(raw) > MAX:
        raise ValueError('그림 크기가 잘못됨')
    d = cache_dir()
    h = hashlib.sha1(raw).hexdigest()
    png = os.path.join(d, h + '.png')
    if os.path.exists(png):
        with open(png, 'rb') as f:
            return f.read(), True
    with _lock:
        if not os.path.exists(png):
            src = os.path.join(d, f'{h}.srv.{ext}')
            part = os.path.join(d, f'{h}.srv.part')
            try:
                with open(src, 'wb') as f:
                    f.write(raw)
                enc = base64.b64encode(_ps(src, part).encode('utf-16le')).decode('ascii')
                r = subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-WindowStyle', 'Hidden', '-EncodedCommand', enc],
                                   capture_output=True, timeout=TIMEOUT, creationflags=NOWIN)
                if r.returncode or not os.path.exists(part) or not os.path.getsize(part):
                    raise RuntimeError('그림을 PNG 로 못 바꿈')
                os.replace(part, png)      # PC 보기가 반쯤 쓴 파일을 읽지 않게
            finally:
                for p in (src, part):
                    try:
                        os.remove(p)
                    except OSError:
                        pass
    with open(png, 'rb') as f:
        return f.read(), False


if __name__ == '__main__':
    with open(sys.argv[1], 'rb') as f:
        b, hit = to_png(f.read(), sys.argv[1].rsplit('.', 1)[-1])
    with open(sys.argv[2], 'wb') as f:
        f.write(b)
    print(len(b), 'B', '캐시' if hit else '새로')
