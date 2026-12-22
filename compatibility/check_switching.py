"""Two temporary Edge profiles; synthetic media and intercepted routes only."""
import base64
import io
import json
from pathlib import Path
import tempfile
import wave
from playwright.sync_api import sync_playwright
from compatibility import test_support as s


def check(output):
    buffer = io.BytesIO()
    with wave.open(buffer, 'wb') as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(8000)
        wav.writeframes(b'\0\0' * 8000 * 20)
    media = 'data:audio/wav;base64,' + base64.b64encode(buffer.getvalue()).decode('ascii')
    url = s.models.ENTRY_URL + '/12/resource/_/34'
    contexts, pages = [], []
    flags = ['--disable-background-timer-throttling', '--disable-backgrounding-occluded-windows', '--disable-renderer-backgrounding']
    with tempfile.TemporaryDirectory(prefix='xiaoya-switching-') as temporary, sync_playwright() as pw:
        try:
            for number in (1, 2):
                context = pw.chromium.launch_persistent_context(str(Path(temporary) / ('instance-%d' % number) / 'browser'),
                    channel='msedge', headless=False, viewport={'width': 900, 'height': 600}, args=flags)
                contexts.append(context)
                html = ('<!doctype html><meta charset="utf-8"><title>离线窗口隔离测试 %d</title>' % number
                        + '<h2>离线测试窗口，测试后自动关闭</h2><video muted loop controls src="' + media + '"></video>')
                def handler(body):
                    return lambda route: route.fulfill(status=200, content_type='text/html; charset=utf-8', body=body)
                context.route('**/*', handler(html))
                page = context.pages[0]
                pages.append(page)
                # Playwright normally emulates a focused page. Turn that
                # test-only emulation off so the observed OS focus is real.
                context.new_cdp_session(page).send('Emulation.setFocusEmulationEnabled', {'enabled': False})
                page.goto(url)
                page.evaluate('(n)=>{localStorage.setItem("instance",n);document.cookie="instance="+n+";path=/"}', str(number))
                page.wait_for_function('Number.isFinite(document.querySelector("video").duration) && document.querySelector("video").duration>0')
                page.evaluate('document.querySelector("video").play()')
            def state(page):
                return page.evaluate('''() => ({position:document.querySelector('video').currentTime,
                    paused:document.querySelector('video').paused,visibility:document.visibilityState,
                    focused:document.hasFocus(),storage:localStorage.getItem('instance'),cookie:document.cookie})''')
            pages[0].bring_to_front()
            pages[0].wait_for_timeout(600)
            before = [state(p) for p in pages]
            pages[1].bring_to_front()
            pages[1].wait_for_timeout(1100)
            after = [state(p) for p in pages]
            for n in (0, 1):
                assert after[n]['position'] > before[n]['position'] + .3, (before, after)
                assert not after[n]['paused'], (before, after)
                assert after[n]['storage'] == str(n + 1)
                assert after[n]['cookie'] == 'instance=%d' % (n + 1)
            # A real hidden tab is intentionally distinct from an unfocused
            # window. No visibility/focus API is spoofed for either case.
            tab = contexts[0].new_page()
            contexts[0].new_cdp_session(tab).send('Emulation.setFocusEmulationEnabled', {'enabled': False})
            tab.goto(s.models.ENTRY_URL)
            tab.bring_to_front()
            tab.wait_for_timeout(300)
            hidden = state(pages[0])
            pages[0].bring_to_front()
            pages[0].wait_for_timeout(300)
            returned = state(pages[0])
            result = {'scope':'temporary_profiles_and_synthetic_media_only', 'profiles':2,
                      'cookies_and_local_storage':'isolated', 'simultaneous_media_playback':'passed',
                      'focus_switch_observed':before[0]['focused'] and not after[0]['focused'] and after[1]['focused'],
                      'before':before, 'after':after, 'additional_tab_original_visibility':hidden['visibility'],
                      'return_to_tab':returned['visibility'],
                      'platform_behavior':'not_tested; real platform may pause or stop crediting hidden pages'}
            Path(output).parent.mkdir(parents=True, exist_ok=True)
            Path(output).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return result
        finally:
            for context in reversed(contexts): context.close()


if __name__ == '__main__': check('artifacts/window-switching.json')
