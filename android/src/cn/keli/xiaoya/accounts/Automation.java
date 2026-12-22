package cn.keli.xiaoya.accounts;

/** Common entry point. The standard APK does not contain the optional UI backend classes. */
public final class Automation {
    private static SwitchBackend backend;
    public static boolean enhanced() { return BuildConfig.ENHANCED; }
    public static SwitchBackend backend() {
        if (!enhanced()) return null;
        if (backend == null) {
            try { backend = (SwitchBackend) Class.forName("cn.keli.xiaoya.accounts.UiSwitchBackend").getDeclaredConstructor().newInstance(); }
            catch (Exception ignored) { return null; }
        }
        return backend;
    }
    public static boolean active() { SwitchBackend b=backend(); return b != null && b.active(); }
    public static String status() { SwitchBackend b=backend(); return b == null ? "普通模式：使用系统自动填充" : b.status(); }
    private Automation() { }
}
