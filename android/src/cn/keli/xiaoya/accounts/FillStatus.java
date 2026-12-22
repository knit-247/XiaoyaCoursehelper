package cn.keli.xiaoya.accounts;

import android.content.Context;
import android.content.SharedPreferences;

/** Only a fixed status message and timestamp; no form structure or credentials. */
public final class FillStatus {
    private static SharedPreferences prefs(Context context) { return context.getSharedPreferences("autofill-status", Context.MODE_PRIVATE); }
    public static void set(Context context, String message) {
        prefs(context).edit().putString("message", message).putLong("at", System.currentTimeMillis()).apply();
    }
    public static String get(Context context) { return prefs(context).getString("message", "尚未收到填充请求。可先打开填充测试页。"); }
    private static String key(boolean test) { return test ? "test." : "xiaoya."; }
    public static synchronized void begin(Context context, boolean test) {
        String k = key(test);
        prefs(context).edit().putLong(k + "started", System.currentTimeMillis()).putInt(k + "requests", 0)
            .putLong(k + "lastAt", 0).putString(k + "phase", "WAITING").putString(k + "reason", "")
            .putBoolean(k + "imeRequested", false).putInt(k + "inline", 0).putBoolean(k + "dialog", false).putBoolean(k + "response", false)
            .putInt(k + "fields", 0).putInt(k + "candidates", 0).apply();
        set(context, test ? "等待测试页输入框的填充请求" : "等待小雅登录页请求。请先手动退出当前账号，再点账号或密码框；返回后可复制诊断。");
    }
    public static synchronized void received(Context context, boolean test) {
        SharedPreferences p = prefs(context); String k = key(test);
        SharedPreferences.Editor e = p.edit();
        if (p.getLong(k + "started", 0) == 0) e.putLong(k + "started", System.currentTimeMillis());
        e.putInt(k + "requests", p.getInt(k + "requests", 0) + 1).putLong(k + "lastAt", System.currentTimeMillis())
            .putBoolean(k + "imeRequested", false).putInt(k + "inline", 0).putBoolean(k + "dialog", false).putBoolean(k + "response", false)
            .putString(k + "phase", "RECEIVED").putString(k + "reason", "").putInt(k + "fields", 0).putInt(k + "candidates", 0).apply();
    }
    public static void surfaces(Context context, boolean test, boolean imeRequested, int inline, boolean dialog) {
        String k = key(test);
        prefs(context).edit().putBoolean(k + "imeRequested", imeRequested).putInt(k + "inline", Math.max(0, inline))
            .putBoolean(k + "dialog", dialog).apply();
    }
    public static void responseReturned(Context context, boolean test) {
        prefs(context).edit().putBoolean(key(test) + "response", true).apply();
    }
    public static synchronized void result(Context context, boolean test, FillDiagnostics.Phase phase, String reason, int fields, int candidates) {
        String k = key(test);
        prefs(context).edit().putString(k + "phase", phase.name()).putString(k + "reason", FillDiagnostics.reason(reason))
            .putInt(k + "fields", Math.max(0, fields)).putInt(k + "candidates", Math.max(0, candidates)).apply();
    }
    public static String report(Context context, boolean enabled, boolean installed) {
        SharedPreferences p = prefs(context);
        StringBuilder result = new StringBuilder("小雅自动填充诊断 v" + Target.VERSION
            + "\nAndroid API：" + android.os.Build.VERSION.SDK_INT
            + "\n本工具自动填充已选择：" + enabled + "\n目标小雅已安装：" + installed
            + "\n适配包名：" + Target.PACKAGE + "\n");
        for (boolean test : new boolean[]{false, true}) {
            String k = key(test);
            result.append(FillDiagnostics.section(test, p.getLong(k+"started", 0), p.getInt(k+"requests", 0),
                p.getLong(k+"lastAt", 0), p.getString(k+"phase", "WAITING"), p.getString(k+"reason", ""),
                p.getInt(k+"fields", 0), p.getInt(k+"candidates", 0)));
            result.append("系统回调已返回：").append(p.getBoolean(k+"response", false))
                .append("\n键盘请求内联：").append(p.getBoolean(k+"imeRequested", false))
                .append("\n提供键盘候选数：").append(p.getInt(k+"inline", 0))
                .append("\n提供系统面板资料：").append(p.getBoolean(k+"dialog", false)).append("\n");
        }
        return result.append("\n说明：只统计适配小雅/测试页的请求。0次不证明系统或小雅不支持，也可能尚未进入/聚焦登录框。候选数不证明已展示，返回资料不证明已填入或已登录。\n不包含账号、密码、备注、页面文字和表单内容。").toString();
    }
    private FillStatus() { }
}
