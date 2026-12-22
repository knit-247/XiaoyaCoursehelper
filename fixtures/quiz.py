"""Synthetic quiz DOM shaped after the observed public components."""
PAPER_URL = 'https://example.ai-augmented.com/app/jx-web/course_paper/mycourse/123/456/789/100'
HTML = '''<!doctype html><html lang="zh-CN"><body><main><h3>合成测试题卷</h3>
<div class="ta_paper_questions">
<div class="ant-form-item"><div class="exam_question_stem"><span class="sequence">1.</span><div class="stem_title">2+2等于多少？</div></div>
<div class="question_single_subject" id="question_1"><label><input type="radio" name="q1">A. 3</label><label><input type="radio" name="q1">B. 4</label></div></div>
<div class="ant-form-item"><div class="exam_question_stem"><div class="stem_title">选择质数</div></div>
<div class="question_multiple_subject" id="question_2"><label><input type="checkbox">A. 2</label><label><input type="checkbox">B. 3</label><label><input type="checkbox">C. 4</label></div></div>
<div class="ant-form-item"><div class="exam_question_stem"><div class="stem_title">地球围绕太阳运动</div></div>
<div class="question_estimate_subject" id="question_3"><label><input type="radio" name="q3">正确</label><label><input type="radio" name="q3">错误</label></div></div>
<div class="ant-form-item"><div class="exam_question_stem"><div class="stem_title">浙江省会和中国首都分别是____、____。</div></div>
<div class="question_gap_subject" id="question_4"><textarea placeholder="答题区"></textarea><textarea placeholder="答题区"></textarea></div></div>
<div class="ant-form-item"><div class="exam_question_stem"><div class="stem_title">请上传实验文件</div></div>
<div class="question_attach_subject" id="question_5"><input type="file"></div></div>
</div><button id="submit" onclick="window.submitted=true">提交</button></main>
<script>window.submitted=false;window.inputs=0;document.addEventListener('input',()=>window.inputs++);</script>
</body></html>'''


def response_for(payload):
    import json
    questions = json.loads(payload['messages'][1]['content'])['questions']
    rows = []
    for q in questions:
        choices = {'question_1': ['o1'], 'question_2': ['o0', 'o1'], 'question_3': ['o0']}
        rows.append({'question_id': q['question_id'], 'content_fingerprint': q['content_fingerprint'],
                     'selected_option_ids': choices.get(q['question_id'], ['o0'] if q['options'] else []),
                     'blank_answers': ['杭州', '北京'] if q['type'] == 'fill_blank' else [], 'needs_review': False})
    return {'choices': [{'finish_reason': 'stop', 'message': {'content': json.dumps({'answers': rows}, ensure_ascii=False)}}]}
