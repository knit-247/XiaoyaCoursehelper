package cn.keli.xiaoya.accounts;

import java.util.ArrayList;
import java.util.List;
import java.util.Locale;

/** Metadata-only policy, independent of Android, never consumes entered text. */
public final class FormPolicy {
    public static final class Field {
        public final int token;
        public final String id, hint;
        public final String[] hints;
        public final int inputType;
        public final boolean focused, eligible;
        public Field(int token, String id, String hint, String[] hints, int inputType, boolean focused, boolean eligible) {
            this.token = token; this.id = safe(id).toLowerCase(Locale.ROOT); this.hint = safe(hint);
            this.hints = hints == null ? new String[0] : hints;
            this.inputType = inputType; this.focused = focused; this.eligible = eligible;
        }
        boolean hintIs(String... values) {
            for (String h : hints) for (String value : values) if (value.equalsIgnoreCase(h)) return true;
            return false;
        }
        boolean secret() {
            int cls = inputType & 15, variation = inputType & 4080;
            return hintIs("password") || (cls == 1 && (variation == 128 || variation == 144 || variation == 224))
                || (cls == 2 && variation == 16) || id.contains("password") || id.contains("passwd")
                || hint.contains("密码");
        }
        boolean newSecret() {
            return hintIs("newPassword", "newUsername") || id.contains("confirm") || id.contains("new_password")
                || hint.contains("确认密码") || hint.contains("新密码") || hint.contains("再次输入");
        }
        boolean code() {
            return hintIs("smsOTPCode", "emailOTPCode", "smsOTP", "creditCardSecurityCode")
                || id.contains("captcha") || id.contains("verify") || id.contains("otp")
                || hint.contains("验证码") || hint.contains("动态码");
        }
        boolean user() {
            return hintIs("username", "emailAddress", "phone", "phoneNumber") || id.contains("username")
                || id.contains("account") || id.contains("phone") || id.contains("mobile") || id.contains("email")
                || id.contains("student") || hint.contains("账号") || hint.contains("用户名")
                || hint.contains("手机号") || hint.contains("学号") || hint.contains("邮箱");
        }
    }
    public static final class Match {
        public final int username, password;
        public final String reason;
        Match(int user, int pass, String reason) { username = user; password = pass; this.reason = reason; }
        public boolean valid() { return username >= 0 && password >= 0 && username != password; }
    }
    public static boolean allowed(String pkg, String activity) {
        return Target.PACKAGE.equals(pkg) || (Target.HELPER_PACKAGE.equals(pkg) && Target.TEST_ACTIVITY.equals(activity));
    }
    public static Match match(String pkg, String activity, boolean web, List<Field> fields, boolean manual) {
        if (!allowed(pkg, activity)) return no("非适配应用，不提供账号");
        if (web) return no("当前为网页认证，本版尚未适配该登录域");
        List<Field> passwords = new ArrayList<>(), users = new ArrayList<>(), plain = new ArrayList<>();
        Field focused = null;
        for (Field f : fields) {
            if (!f.eligible) continue;
            if (f.newSecret()) return no("注册或修改密码页面，不提供登录填充");
            if (f.focused) {
                if (focused != null) return no("焦点不明确，未提供填充");
                focused = f;
            }
            if (f.code()) continue;
            if (f.secret()) passwords.add(f);
            else { plain.add(f); if (f.user()) users.add(f); }
        }
        if (passwords.size() != 1) return no("未识别到唯一密码框，请进入密码登录页");
        if (users.isEmpty() && plain.size() == 1) users.add(plain.get(0));
        if (users.size() != 1) return no("未识别到唯一账号框，等待页面适配");
        Field user = users.get(0), pass = passwords.get(0);
        // Android may prefetch a complete login form before a field reports focus.
        // Returning nothing here can leave the system without candidates when focus arrives.
        // These IDs create locked suggestions only; selecting and confirming still gates decryption.
        if (focused != null && focused.token != user.token && focused.token != pass.token)
            return no("焦点不在账号密码框，不提供填充");
        return new Match(user.token, pass.token, focused == null
            ? "已识别账号与密码框（无焦点预取，可先提供候选）" : "已识别账号与密码框");
    }
    private static Match no(String reason) { return new Match(-1, -1, reason); }
    private static String safe(String value) { return value == null ? "" : value; }
    private FormPolicy() { }
}
