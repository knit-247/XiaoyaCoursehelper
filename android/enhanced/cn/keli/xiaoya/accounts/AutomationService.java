package cn.keli.xiaoya.accounts;

import android.accessibilityservice.AccessibilityService;
import android.accessibilityservice.AccessibilityServiceInfo;
import android.content.Intent;
import android.graphics.Color;
import android.graphics.PixelFormat;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.view.Gravity;
import android.view.View;
import android.view.WindowManager;
import android.view.accessibility.AccessibilityEvent;
import android.view.accessibility.AccessibilityNodeInfo;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.TextView;

/** Only observes the target while a user-started request is active. */
public final class AutomationService extends AccessibilityService {
    private final Handler handler=new Handler(Looper.getMainLooper());
    private final Runnable tick=this::inspect;
    private boolean scheduled;
    private Account account;
    private SwitchEngine engine;
    private View overlay;
    private TextView caption;
    private Button schoolReady, identityReady;
    public boolean active() { return account!=null && engine!=null; }
    @Override protected void onServiceConnected() {
        UiSwitchBackend.service=this;
        AccessibilityServiceInfo info=getServiceInfo(); info.packageNames=new String[]{Target.PACKAGE};
        info.eventTypes=AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED|AccessibilityEvent.TYPE_WINDOW_CONTENT_CHANGED|AccessibilityEvent.TYPE_VIEW_CLICKED;
        setServiceInfo(info); UiSwitchBackend.lastStatus="增强辅助已连接，点击账号的一键切号才开始操作";
    }
    public void start(Account selected) {
        stop("准备一键切号"); account=selected; engine=new SwitchEngine(SystemClock.elapsedRealtime());
        UiSwitchBackend.lastStatus="正在等待小雅页面"; kick();
    }
    public void stop(String message) {
        if(engine!=null) engine.cancel(); engine=null; account=null;
        handler.removeCallbacks(tick); scheduled=false; hide(); UiSwitchBackend.lastStatus=message;
    }
    private void kick() { if(!scheduled && active()) { scheduled=true; handler.postDelayed(tick,300); } }
    @Override public void onAccessibilityEvent(AccessibilityEvent event) {
        if(active() && Target.PACKAGE.contentEquals(event.getPackageName()==null?"":event.getPackageName())) kick();
    }
    private void inspect() {
        scheduled=false;
        if(!active()) { hide(); return; }
        try {
            Account fresh=new AccountStore(this).find(account.id);
            if(!fresh.username.equals(account.username) || !fresh.school.equals(account.school)
                || !fresh.encryptedPassword.equals(account.encryptedPassword)) { stop("账号资料已改变，已停止，请重新选择账号"); return; }
            SwitchScreen screen=new SwitchScreen(getRootInActiveWindow(),account);
            SwitchEngine.Action action=engine.next(screen.facts,SystemClock.elapsedRealtime());
            if(!Target.PACKAGE.equals(screen.facts.packageName)) {
                hide(); UiSwitchBackend.lastStatus="当前不在小雅，已暂停；回到小雅后继续，总等待仍计时";
            }
            switch(action) {
                case DONE: complete("已核对目标学校及账号，一键切号完成"); return;
                case FAILED: stop("一键切号已停止：登录被拒绝或控件操作未成功，不会重复提交"); return;
                case TIMED_OUT: stop("等待已达3分钟，已停止；请检查小雅页面后重试"); return;
                case CANCELLED: stop("一键切号已停止"); return;
                case WAIT: break;
                case CHALLENGE: UiSwitchBackend.lastStatus="请手动完成验证码或安全验证，完成后继续"; break;
                case MANUAL: UiSwitchBackend.lastStatus="未知页面或表单变化，请手动进入目标账号的密码登录页后继续"; break;
                case MANUAL_SCHOOL: UiSwitchBackend.lastStatus="请手动选择配置的学校；回到登录页核对后点“学校已选”"; break;
                case VERIFY_ACCOUNT: UiSwitchBackend.lastStatus="已离开登录页，请核对小雅学校和当前账号，再点“确认账号”"; break;
                default:
                    AccessibilityNodeInfo current=getRootInActiveWindow();
                    if(current==null || !Target.PACKAGE.contentEquals(current.getPackageName()==null?"":current.getPackageName())
                        || current.getWindowId()!=screen.windowId) { hide(); break; }
                    String password=action==SwitchEngine.Action.FILL_PASSWORD ? new Vault().decrypt(new AccountStore(this).find(account.id)) : "";
                    boolean success=screen.perform(action,account,password);
                    engine.acknowledge(action,success,SystemClock.elapsedRealtime());
                    UiSwitchBackend.lastStatus=description(action);
            }
            if(active() && Target.PACKAGE.equals(screen.facts.packageName)) show();
        } catch(Exception ignored) { stop("页面或账号资料未能可靠读取，已停止；请检查后重新发起"); return; }
        if(active() && !scheduled) { scheduled=true; handler.postDelayed(tick,850); }
    }
    private void confirm(boolean school) {
        if(!active()) return;
        try {
            SwitchScreen screen=new SwitchScreen(getRootInActiveWindow(),account);
            if(school) {
                if(engine.confirmSchool(screen.facts,SystemClock.elapsedRealtime())) {
                    UiSwitchBackend.lastStatus="学校已由你确认，继续填写所选账号"; kick();
                }
            } else if(engine.confirmIdentity(screen.facts,SystemClock.elapsedRealtime())) complete("目标学校及账号已由你核对，一键切号完成");
        } catch(Exception ignored) { stop("确认时页面已变化，已停止，请重新发起"); }
    }
    private void complete(String message) {
        try { if(account!=null) new AccountStore(this).confirmed(account.id); }
        catch(Exception ignored) { message+="；确认时间未能保存"; }
        stop(message);
    }
    private String description(SwitchEngine.Action action) {
        switch(action) {
            case MY:return "正在进入个人页"; case SETTINGS:return "正在打开设置";
            case LOGOUT:return "正在退出当前账号"; case CONFIRM_LOGOUT:return "正在确认退出";
            case PASSWORD_MODE:return "正在进入密码登录"; case OPEN_SCHOOL:return "正在打开学校选择";
            case SCHOOL_QUERY:return "正在搜索配置的学校"; case SELECT_SCHOOL:return "正在选择配置的学校";
            case FILL_USERNAME:return "正在填写所选账号"; case FILL_PASSWORD:return "正在填写所选账号的密码";
            case SUBMIT:return "登录已提交一次，等待小雅返回"; default:return "正在切换";
        }
    }
    private int dp(int n) { return (int)(n*getResources().getDisplayMetrics().density+.5f); }
    private void show() {
        if(overlay==null) {
            LinearLayout panel=new LinearLayout(this); panel.setOrientation(LinearLayout.VERTICAL); panel.setPadding(dp(12),dp(6),dp(12),dp(6)); panel.setBackgroundColor(Color.rgb(18,48,77));
            caption=new TextView(this); caption.setTextColor(Color.WHITE); caption.setTextSize(12); panel.addView(caption);
            LinearLayout actions=new LinearLayout(this); panel.addView(actions);
            schoolReady=new Button(this); schoolReady.setText("学校已选"); schoolReady.setOnClickListener(v->confirm(true)); actions.addView(schoolReady,new LinearLayout.LayoutParams(0,-2,1));
            identityReady=new Button(this); identityReady.setText("确认账号"); identityReady.setOnClickListener(v->confirm(false)); actions.addView(identityReady,new LinearLayout.LayoutParams(0,-2,1));
            Button stop=new Button(this); stop.setText("停止"); stop.setOnClickListener(v->stop("你已停止一键切号")); actions.addView(stop,new LinearLayout.LayoutParams(0,-2,1));
            WindowManager.LayoutParams params=new WindowManager.LayoutParams(getResources().getDisplayMetrics().widthPixels-dp(24),-2,
                WindowManager.LayoutParams.TYPE_ACCESSIBILITY_OVERLAY,WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE|WindowManager.LayoutParams.FLAG_NOT_TOUCH_MODAL|WindowManager.LayoutParams.FLAG_SECURE,PixelFormat.TRANSLUCENT);
            params.gravity=Gravity.TOP|Gravity.CENTER_HORIZONTAL; params.y=dp(30);
            getSystemService(WindowManager.class).addView(panel,params); overlay=panel;
        }
        caption.setText(UiSwitchBackend.lastStatus);
        schoolReady.setVisibility(engine.awaitingSchool()?View.VISIBLE:View.GONE);
        identityReady.setVisibility(engine.awaitingIdentity()?View.VISIBLE:View.GONE);
    }
    private void hide() {
        if(overlay!=null) { try { getSystemService(WindowManager.class).removeView(overlay); } catch(Exception ignored) { } }
        overlay=null; caption=null; schoolReady=null; identityReady=null;
    }
    @Override public void onInterrupt() { stop("系统已中断增强辅助"); }
    @Override public boolean onUnbind(Intent intent) { stop("增强辅助已断开"); UiSwitchBackend.service=null; return super.onUnbind(intent); }
    @Override public void onDestroy() { stop("增强辅助已关闭"); UiSwitchBackend.service=null; handler.removeCallbacksAndMessages(null); super.onDestroy(); }
}
