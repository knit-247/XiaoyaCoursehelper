() => {
    const norm = s => (s || '').replace(/\s+/g, ' ').trim();
    const visible = e => !!e && !!(e.getClientRects().length) && getComputedStyle(e).visibility !== 'hidden';
    const area = document.querySelector('.ta_paper_questions') || document.querySelector('main') || document.body;
    const all = [...area.querySelectorAll('[id^="question_"][class*="_subject"]')];
    const subjects = all.filter(visible);
    if (all.length > subjects.length) return {error: '当前存在隐藏题目，请切换为整卷显示后重新读取。'};
    const questions = subjects.map((section, index) => {
        let root = section.parentElement;
        while (root && root !== area && !(root.querySelector('.exam_question_stem') &&
               root.querySelectorAll('[id^="question_"][class*="_subject"]').length === 1)) root = root.parentElement;
        const header = root?.querySelector('.exam_question_stem');
        const stemNode = header?.querySelector('.stem_title');
        const stem = norm(stemNode?.innerText);
        let kind = 'unsupported';
        if (section.classList.contains('question_single_subject')) kind = 'single_choice';
        if (section.classList.contains('question_multiple_subject')) kind = 'multiple_choice';
        if (section.classList.contains('question_estimate_subject')) kind = 'true_false';
        if (section.classList.contains('question_gap_subject')) kind = 'fill_blank';
        const choices = [...section.querySelectorAll('input[type="radio"], input[type="checkbox"]')];
        const blanks = [...section.querySelectorAll('textarea[placeholder="答题区"], input[type="text"]')];
        let issue = '';
        if (!header || !stemNode || !stem) issue = '无法可靠读取完整题干';
        if (stemNode?.querySelector('img, canvas')) issue = '题干含需人工查看的图片';
        if (kind === 'fill_blank' && !blanks.length) issue = '未识别到填空输入框';
        if (kind !== 'fill_blank' && kind !== 'unsupported' && choices.length < 2) issue = '选项尚未完整加载';
        const options = choices.map((input, i) => ({
            id: 'o' + i, text: norm(input.closest('label')?.innerText || input.getAttribute('aria-label'))
        }));
        if (options.some(o => !o.text)) issue = '选项含无法读取的内容';
        if (choices.some(input => input.closest('label')?.querySelector('img, canvas'))) issue = '选项含需人工查看的图片';
        if (choices.length && section.querySelector('textarea, input[type="text"]')) issue = '选项包含需要文字补充的输入框';
        const controls = kind === 'fill_blank' ? blanks : choices;
        return {
            id: section.id, ordinal: index + 1, kind, stem, options,
            blank_count: kind === 'fill_blank' ? blanks.length : 0,
            selected: choices.flatMap((c, i) => c.checked ? ['o' + i] : []),
            blanks: kind === 'fill_blank' ? blanks.map(c => c.value) : [],
            editable: !!controls.length && controls.every(c => !c.disabled && !c.readOnly), issue
        };
    });
    const accounted = subjects.reduce((n, s) => n + s.querySelectorAll('input[type="radio"], input[type="checkbox"], textarea[placeholder="答题区"]').length, 0);
    const found = [...area.querySelectorAll('input[type="radio"], input[type="checkbox"], textarea[placeholder="答题区"]')]
        .filter(e => visible(e.closest('label') || e)).length;
    if (found > accounted) return {error: '页面存在尚未识别的答题控件，请保留页面并反馈适配。'};
    return {title: norm(document.querySelector('main h3, h3, .paper_title')?.innerText || document.title), questions};
}
