"""Local, synthetic pages with the verified production DOM shape."""
import html
import json
from urllib.parse import urlsplit, parse_qs

from models import ENTRY_URL

COURSE = '离线测试课程'
TITLES = ['甲视频.mp4', '乙视频.mp4', '课后测验', '新建笔记']
DEADLINE = '2026-12-27 23:59'


class FakeSite:
    def __init__(self):
        self.done = set()
        self.allow_finish = True
        self.reset_header = False
        self.incomplete_list = False
        self.unavailable = set()
        self.finished_in_full_scope = set()
        self.extra_tasks = []
        self.completable_filter_checked = True
        self.visited = []

    def install(self, context):
        context.route('https://example.ai-augmented.com/**', self.route)

    def route(self, route):
        path = urlsplit(route.request.url).path
        if path == '/fixture-finish':
            ident = parse_qs(urlsplit(route.request.url).query)['id'][0]
            if self.allow_finish:
                self.done.add(ident)
            route.fulfill(json={'ok': self.allow_finish})
        elif '/resource/' in path:
            ident = path.rsplit('/', 1)[-1]
            self.visited.append(ident)
            route.fulfill(content_type='text/html; charset=utf-8', body=self.resource(ident))
        else:
            route.fulfill(content_type='text/html; charset=utf-8', body=self.home())

    def home(self):
        cards = []
        available = []
        expected = 0
        default_tasks = [(title, '测验' if n == 3 else '自主观看')
                         for n, title in enumerate(TITLES, 1)]
        for n, (title, kind) in enumerate(default_tasks + self.extra_tasks, 1):
            task_id = str(n)
            if task_id in self.done and task_id not in self.finished_in_full_scope:
                continue
            completable = task_id not in self.done and task_id not in self.unavailable
            expected += int(completable)
            if self.incomplete_list and n == 2:
                continue
            card = f'''<div class="gutter-row ta_watch"><div class="ta_cardheader">
                <a class="group-resource-link" href="{ENTRY_URL}/123/resource/456/{n}">{html.escape(title)}</a>
                <a>来自</a><a class="group_link" title="{COURSE}">{COURSE}</a></div>
                <div class="xy_taskCard_bottom"><span>{DEADLINE}</span></div>
                <div class="ta_taskType"><span class="ant-tag">{kind}</span></div></div>'''
            cards.append(card)
            if completable:
                available.append(card)

        empty = '<div>暂无任务</div>'
        all_html = ''.join(cards) or empty
        available_html = ''.join(available) or empty
        shown_html = available_html if self.completable_filter_checked else all_html
        checkbox_state = 'checked' if self.completable_filter_checked else ''
        return f'''<!doctype html><html lang="zh-CN"><body>
            <div class="user_info"><div class="name">测试用户<br>测试学校</div></div>
            <div title="点击查看/刷新待完成学习任务" onclick="document.getElementById('tasks').style.display='block'">待完成任务</div>
            <div role="dialog" style="display:none">隐藏弹窗</div>
            <div role="dialog" id="tasks" style="display:none">
              <div role="tab" aria-selected="true">待完成任务【{expected}项待完成学习任务】</div>
              <label><input type="radio" name="scope" checked>显示每周任务</label>
              <label><input type="radio" name="scope">显示全部任务</label>
              <label><input type="checkbox" {checkbox_state} onchange="setTaskFilter(this.checked)">仅显示可完成任务</label>
              <div class="task_card">{shown_html}</div>
            </div>
            <script>
              function setTaskFilter(checked) {{
                document.querySelector('.task_card').innerHTML =
                    checked ? {json.dumps(available_html)} : {json.dumps(all_html)};
              }}
            </script></body></html>'''

    def resource(self, ident):
        title = TITLES[int(ident) - 1]
        done = ident in self.done and not self.reset_header
        icon = 'xy_btn_task_finish iconfont icon-studied' if done else 'xy_btn_task_normal iconfont icon-dianwowanchengrenwu'
        text = '已完成' if done else '点我完成任务'
        return f'''<!doctype html><html lang="zh-CN"><body>
        <div class="group-resource-header"><div class="header-title"><a class="header-title-path" title="{COURSE}">{COURSE}</a></div>
        <div class="header-file" title="{title}">{title}</div>
        <div class="progress_container">已观看:0%</div>
        <div class="ta_icon_btn" onclick="finishTask()"><div class="btn_content"><i class="{icon}"></i>{text}</div></div></div>
        <div class="ali_player_wrapper"><div class="prism-player" style="width:800px;height:150px;background:#ddd">
          <video></video><button class="prism-play-btn" onclick="playing=!playing">播放/暂停</button>
          <button class="prism-setting-btn" onclick="document.querySelector('.prism-setting-list').style.display='block'">设置</button>
          <div class="prism-setting-list" style="display:none"><button class="prism-setting-speed" onclick="document.querySelector('.prism-speed-selector').style.display='block'">倍速</button></div>
          <div class="prism-speed-selector" style="display:none"><ul>
            {''.join(f'<li onclick="setRate({rate})">{label}</li>' for rate, label in [(0.5, '0.5X'), (1, '正常'), (1.25, '1.25X'), (1.5, '1.5X'), (2, '2X')])}
          </ul></div>
        </div></div>
        <script>
        let playing=false, elapsed=0;
        const video=document.querySelector('video');
        Object.defineProperties(video, {{duration:{{get:()=>3}}, currentTime:{{get:()=>elapsed}},
            paused:{{get:()=>!playing}}, ended:{{get:()=>elapsed>=3}}}});
        video.pause=()=>{{playing=false;}};
        function setRate(r){{video.playbackRate=r; document.querySelector('.prism-speed-selector').style.display='none';document.querySelector('.prism-setting-list').style.display='none';}}
        setInterval(()=>{{if(playing && elapsed<3){{elapsed=Math.min(3,elapsed+.2*video.playbackRate);document.querySelector('.progress_container').textContent='已观看:'+Math.floor(elapsed/3*100)+'%';}}}},200);
        async function finishTask(){{
            const r=await fetch('/fixture-finish?id={ident}');const data=await r.json();
            if(data.ok)document.querySelector('.btn_content').innerHTML='<i class="xy_btn_task_finish iconfont icon-studied"></i>已完成';
        }}
        </script></body></html>'''
