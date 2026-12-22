"""Render the XyaFlow Fold-X brand emblem into SVG, 512px PNG, and multi-size ICO."""
from io import BytesIO
from pathlib import Path
from PIL import Image
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]

ICON_SVG = '''<svg xmlns="http://www.w3.org/2000/svg" width="512" height="512" viewBox="0 0 512 512">
  <defs>
    <linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0" stop-color="#1E1B4B"/>
      <stop offset="1" stop-color="#0B1026"/>
    </linearGradient>
    <radialGradient id="glow" cx="0.3" cy="0.2" r="0.8">
      <stop offset="0" stop-color="#818CF8" stop-opacity="0.35"/>
      <stop offset="1" stop-color="#818CF8" stop-opacity="0"/>
    </radialGradient>
    <linearGradient id="a1" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0" stop-color="#818CF8"/>
      <stop offset="1" stop-color="#4338CA"/>
    </linearGradient>
    <linearGradient id="a2" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0" stop-color="#6366F1"/>
      <stop offset="1" stop-color="#312E81"/>
    </linearGradient>
    <linearGradient id="b1" x1="0" y1="1" x2="1" y2="0">
      <stop offset="0" stop-color="#E0F2FE"/>
      <stop offset="1" stop-color="#FFFFFF"/>
    </linearGradient>
    <linearGradient id="b2" x1="0" y1="1" x2="1" y2="0">
      <stop offset="0" stop-color="#7DD3FC"/>
      <stop offset="1" stop-color="#BAE6FD"/>
    </linearGradient>
    <linearGradient id="rim" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#FFFFFF" stop-opacity="0.22"/>
      <stop offset="1" stop-color="#FFFFFF" stop-opacity="0.02"/>
    </linearGradient>
    <filter id="sh" x="-30%" y="-30%" width="160%" height="160%">
      <feDropShadow dx="0" dy="10" stdDeviation="12" flood-color="#020617" flood-opacity="0.55"/>
    </filter>
  </defs>
  <rect x="16" y="16" width="480" height="480" rx="112" fill="url(#bg)"/>
  <rect x="16" y="16" width="480" height="480" rx="112" fill="url(#glow)"/>
  <rect x="17.5" y="17.5" width="477" height="477" rx="110.5" fill="none" stroke="url(#rim)" stroke-width="3"/>
  <!-- Back bar: top-left to bottom-right, two folded facets -->
  <polygon points="132,124 214,124 380,388 298,388" fill="url(#a1)"/>
  <polygon points="132,124 173,124 339,388 298,388" fill="url(#a2)"/>
  <!-- Front bar: bottom-left to top-right, two folded facets -->
  <g filter="url(#sh)">
    <polygon points="298,124 380,124 214,388 132,388" fill="url(#b1)"/>
    <polygon points="339,124 380,124 214,388 173,388" fill="url(#b2)"/>
  </g>
</svg>
'''


def render_png_bytes(svg: str, size: int = 1024) -> bytes:
    html = (
        '<!doctype html><html><body style="margin:0;padding:0;background:transparent;'
        f'width:{size}px;height:{size}px;overflow:hidden;">'
        + svg.replace('width="512" height="512"', f'width="{size}" height="{size}"')
        + '</body></html>'
    )
    with sync_playwright() as p:
        browser = p.chromium.launch(channel='msedge', headless=True)
        page = browser.new_page(viewport={'width': size, 'height': size}, device_scale_factor=1)
        page.set_content(html)
        data = page.screenshot(type='png', omit_background=True)
        browser.close()
    return data


def main():
    assets = ROOT / 'assets'
    assets.mkdir(exist_ok=True)
    web_assets = assets / 'web'
    web_assets.mkdir(exist_ok=True)
    site_dir = ROOT / 'site'
    site_dir.mkdir(exist_ok=True)

    # Write unified vector SVG across desktop assets, WebView2 UI, and public portal
    for target in (assets / 'app.svg', web_assets / 'brand.svg', site_dir / 'logo.svg'):
        target.write_text(ICON_SVG, encoding='utf-8')

    # Render crisp 1024px master via Edge Chromium, then Lanczos-downsample to 512px PNG & multi-size ICO
    master = Image.open(BytesIO(render_png_bytes(ICON_SVG, 1024))).convert('RGBA')
    png512 = master.resize((512, 512), Image.Resampling.LANCZOS)
    png512.save(assets / 'app.png', format='PNG', optimize=True)

    ico_sizes = [(n, n) for n in (16, 24, 32, 48, 64, 128, 256)]
    master.save(assets / 'app.ico', format='ICO', sizes=ico_sizes)
    print('ICON_CREATED', assets / 'app.ico', (assets / 'app.ico').stat().st_size)


if __name__ == '__main__':
    main()
