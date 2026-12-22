package cn.keli.xiaoya.accounts;

/** Export only fixed phases/reasons and counts, never arbitrary status or view content. */
public final class FillDiagnostics {
    public enum Phase {
        WAITING("等待输入框请求"), RECEIVED("已收到表单请求"), REJECTED("表单识别未通过"),
        CANDIDATES("已建立候选；是否展示需手机确认"), NO_ACCOUNTS("没有带密码的账号"),
        ERROR("处理未完成"), CONFIRMATION("已打开填写确认页"), CANCELLED("请求或填写确认已取消"),
        RETURNED("已返回填写资料；不代表登录成功");
        public final String label;
        Phase(String label) { this.label = label; }
    }
    private static final String[] REASONS = {
        "非适配应用，不提供账号", "当前为网页认证，本版尚未适配该登录域",
        "注册或修改密码页面，不提供登录填充", "焦点不明确，未提供填充",
        "未识别到唯一密码框，请进入密码登录页", "未识别到唯一账号框，等待页面适配",
        "请点击账号或密码输入框", "焦点不在账号密码框，不提供填充", "已识别账号与密码框",
        "页面结构过大，未提供填充", "已识别账号与密码框（无焦点预取，可先提供候选）"
    };
    public static String reason(String value) {
        for (String allowed : REASONS) if (allowed.equals(value)) return allowed;
        return "";
    }
    public static Phase phase(String value) {
        try { return Phase.valueOf(value); } catch (Exception ignored) { return Phase.WAITING; }
    }
    public static String section(boolean test, long started, int requests, long lastAt,
            String phase, String reason, int fields, int candidates) {
        return (test ? "【内置测试页】" : "【小雅】")
            + "\n本轮开始时间(ms)：" + Math.max(0, started)
            + "\n本轮已记录请求：" + Math.max(0, requests)
            + "\n最后请求时间(ms)：" + Math.max(0, lastAt)
            + "\n阶段：" + phase(phase).label
            + "\n识别结果：" + reason(reason)
            + "\n系统提供的文本字段数：" + Math.max(0, fields)
            + "\n候选数：" + Math.max(0, candidates) + "\n";
    }
    private FillDiagnostics() { }
}
