package cn.keli.xiaoya.accounts;

import android.content.Context;

/** Optional enhanced implementation. No network/API implementation is fabricated here. */
public final class UiSwitchBackend implements SwitchBackend {
    static AutomationService service;
    static String lastStatus="增强辅助待命；请先在系统启用，再主动点一键切号";
    public UiSwitchBackend() { }
    public boolean connected() { return service!=null; }
    public boolean active() { return service!=null && service.active(); }
    public void start(Context context,Account account) throws Exception {
        if(service==null) throw new IllegalStateException("辅助未连接");
        if(account.school.isEmpty() || !account.hasPassword()) throw new IllegalArgumentException("请配置学校与密码");
        service.start(account);
    }
    public void stop() { if(service!=null) service.stop("你已停止一键切号"); }
    public String status() { return lastStatus; }
}
