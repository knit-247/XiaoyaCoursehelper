package cn.keli.xiaoya.accounts;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.os.Bundle;
import android.provider.Settings;
import android.text.Editable;
import android.text.InputType;
import android.text.TextWatcher;
import android.view.Gravity;
import android.view.View;
import android.view.autofill.AutofillManager;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.CheckBox;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;
import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.List;
import java.util.Locale;

public final class MainActivity extends Activity {
    private final int NAVY = Color.rgb(18, 48, 77), TEAL = Color.rgb(10, 127, 128), MUTED = Color.rgb(100, 116, 134);
    private LinearLayout cards;
    private TextView flowStatus, environment;
    private EditText search;
    private AccountStore store;

    @Override public void onCreate(Bundle saved) {
        super.onCreate(saved);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        store = new AccountStore(this);
        ScrollView scroll = new ScrollView(this); scroll.setFillViewport(true);
        LinearLayout page = column(); page.setPadding(dp(20), dp(12), dp(20), dp(24));
        page.setBackgroundColor(Color.rgb(242, 246, 250)); scroll.addView(page);
        scroll.setOnApplyWindowInsetsListener((v, insets) -> {
            v.setPadding(insets.getSystemWindowInsetLeft(), insets.getSystemWindowInsetTop(),
                         insets.getSystemWindowInsetRight(), insets.getSystemWindowInsetBottom());
            return insets;
        });
        TextView badge = text((Automation.enhanced()?"增强测试版":"普通测试版") + "  /  v" + Target.VERSION, 12, TEAL); page.addView(badge);
        TextView title = text("小雅账号管家", 29, NAVY); title.setTypeface(null, Typeface.BOLD); margin(page, title, 10);
        margin(page, text("本机账号管理 · 系统自动填充", 14, MUTED), 6);
        LinearLayout status = panel(); margin(page, status, 20);
        environment = text("", 13, TEAL); status.addView(environment);
        flowStatus = text("", 14, NAVY); margin(status, flowStatus, 10);
        LinearLayout statusButtons = row(); margin(status, statusButtons, 8);
        Button enable = button("设置自动填充", () -> showAutofillHelp()); statusButtons.addView(enable, weight());
        Button open = button("打开小雅", () -> launchTarget()); statusButtons.addView(open, weight());
        margin(status, button("填充测试页", () -> startActivity(new Intent(this, FillTestActivity.class))), 4);
        LinearLayout diagnosisButtons = row(); margin(status, diagnosisButtons, 4);
        diagnosisButtons.addView(button("查看诊断", () -> showDiagnostics()), weight());
        diagnosisButtons.addView(button("复制诊断", () -> copyDiagnostics()), weight());
        margin(status, text("小雅主页不会自动切号。请手动进入密码登录页、点击输入框；若无候选，回来复制诊断即可反馈。", 12, MUTED), 8);
        if(Automation.enhanced()) {
            LinearLayout enhanced = row(); margin(status, enhanced, 8);
            enhanced.addView(button("启用增强辅助", () -> showAutomationHelp()), weight());
            enhanced.addView(button("停止一键切号", () -> { SwitchBackend b=Automation.backend(); if(b!=null) b.stop(); updateStatus(); }), weight());
            margin(status, text("一键切号需你主动启用辅助并配置账号学校；普通选用和自动填充仍可独立使用。", 12, MUTED), 6);
        }
        LinearLayout heading = row(); heading.setGravity(Gravity.CENTER_VERTICAL); margin(page, heading, 22);
        TextView accounts = text("我的账号", 20, NAVY); accounts.setTypeface(null, Typeface.BOLD);
        heading.addView(accounts, new LinearLayout.LayoutParams(0, -2, 1));
        heading.addView(button("＋ 添加", () -> edit(null)));
        search = new EditText(this); search.setSingleLine(true); search.setTextSize(15);
        search.setHint("搜索备注或登录账号"); search.setInputType(InputType.TYPE_CLASS_TEXT);
        search.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO_EXCLUDE_DESCENDANTS);
        margin(page, search, 8);
        cards = column(); margin(page, cards, 12);
        TextView footer = text("选择系统候选后确认填写，退出与登录由你操作。密码加密保存在本机，卸载后需重新添加。\n本工具为个人开发的非官方辅助工具。", 12, MUTED);
        margin(page, footer, 18);
        margin(page, button("使用说明", () -> showHelp()), 8);
        search.addTextChangedListener(new TextWatcher() {
            public void beforeTextChanged(CharSequence s, int st, int c, int a) { }
            public void onTextChanged(CharSequence s, int st, int before, int count) { renderAccounts(); }
            public void afterTextChanged(Editable e) { }
        });
        setContentView(scroll);
    }
    @Override protected void onResume() { super.onResume(); renderAccounts(); updateStatus(); }

    private boolean autofillEnabled() {
        AutofillManager manager = getSystemService(AutofillManager.class);
        return manager != null && manager.hasEnabledAutofillServices();
    }

    private void updateStatus() {
        boolean installed = getPackageManager().getLaunchIntentForPackage(Target.PACKAGE) != null;
        environment.setText((installed ? "✓ 已检测到小雅智能助手" : "请先安装官方小雅智能助手")
            + "\n" + (autofillEnabled() ? "✓ 已选择本工具自动填充服务" : "请在系统选择本工具的自动填充服务"));
        flowStatus.setText(FillStatus.get(this) + (Automation.enhanced()?"\n增强："+Automation.status():""));
    }
    private void renderAccounts() {
        if (cards == null) return;
        cards.removeAllViews();
        try {
            List<Account> accounts = store.all();
            String query = search.getText().toString().trim().toLowerCase(Locale.ROOT);
            int shown = 0;
            for (Account a : accounts) {
                if (!query.isEmpty() && !a.name.toLowerCase(Locale.ROOT).contains(query)
                        && !a.username.toLowerCase(Locale.ROOT).contains(query)) continue;
                shown++;
                LinearLayout card = panel(); margin(cards, card, 8);
                TextView name = text((a.id.equals(store.preferredId()) ? "首选 · " : "") + a.name, 19, NAVY); name.setTypeface(null, Typeface.BOLD); card.addView(name);
                margin(card, text(a.maskedUsername() + (a.hasPassword() ? "   · 已保存密码" : "   · 手动输入密码"), 13, MUTED), 6);
                margin(card, text(a.school.isEmpty()?(Automation.enhanced()?"学校未配置（一键切号前需填写）":"学校未配置（可选）"):"学校："+a.school, 12, MUTED), 4);
                String used = a.lastFilled == 0 ? "尚未向小雅请求填写" : "上次请求填写：" + new SimpleDateFormat("MM-dd HH:mm", Locale.CHINA).format(new Date(a.lastFilled));
                margin(card, text(used, 12, MUTED), 6);
                LinearLayout actions = row(); margin(card, actions, 10);
                Button switchButton = button("选用并打开", () -> useAccount(a));
                switchButton.setTextColor(Color.WHITE); switchButton.setBackground(tinted(TEAL, 12));
                actions.addView(switchButton, weight());
                actions.addView(button("编辑", () -> edit(a)));
                actions.addView(button("移除", () -> remove(a)));
                if(Automation.enhanced()) margin(card, button("一键切到此账号", () -> startAutomatic(a)), 6);
            }
            if (shown == 0) {
                LinearLayout empty = panel(); margin(cards, empty, 8);
                empty.addView(text(accounts.isEmpty() ? "先添加你的第一个账号" : "没有找到匹配的账号", 18, NAVY));
                margin(empty, text("备注用来区分账号，登录账号填写小雅实际使用的手机号或用户名。", 14, MUTED), 8);
            }
        } catch (Exception ignored) {
            cards.addView(text("账号资料未能读取，原数据已保留。请勿卸载应用。", 15, Color.rgb(160, 60, 50)));
        }
    }
    private void edit(Account previous) {
        SwitchBackend backend=Automation.backend(); if(backend!=null && backend.active()) backend.stop();
        LinearLayout form = column(); form.setPadding(dp(22), dp(10), dp(22), 0);
        EditText name = input(form, "备注名称，例如：本人／备用账号", false);
        EditText username = input(form, "手机号／登录账号", false);
        EditText school = input(form, "学校完整名称（增强切号必填）", false);
        EditText password = input(form, previous == null ? "密码（可选，不填则手动登录）" : "新密码（留空保留已存密码）", true);
        CheckBox forget = new CheckBox(this); forget.setText("不保存密码，仅管理账号资料"); form.addView(forget);
        if (previous != null) { name.setText(previous.name); username.setText(previous.username); school.setText(previous.school); }
        TextView message = text("密码由安卓系统密钥加密。不要填短信验证码。", 12, MUTED); margin(form, message, 8);
        AlertDialog dialog = new AlertDialog.Builder(this).setTitle(previous == null ? "添加账号" : "编辑账号")
            .setView(form).setNegativeButton("取消", null).setPositiveButton("保存", null).create();
        dialog.getWindow();
        dialog.setOnShowListener(d -> {
            dialog.getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
            dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(v -> {
                try {
                    store.save(previous, name.getText().toString(), username.getText().toString(), password.getText().toString(), forget.isChecked(), school.getText().toString());
                    password.setText(""); dialog.dismiss(); renderAccounts(); updateStatus();
                } catch (IllegalArgumentException e) { message.setText(e.getMessage()); }
                catch (Exception ignored) { message.setText("资料未能加密保存，请重试；原记录保持保留。"); }
            });
        });
        dialog.setOnDismissListener(d -> password.setText("")); dialog.show();
    }
    private void remove(Account account) {
        new AlertDialog.Builder(this).setTitle("移除“" + account.name + "”？")
            .setMessage("会删除本工具保存的账号和密码；小雅 App 当前登录状态由小雅管理。")
            .setNegativeButton("取消", null).setPositiveButton("移除", (d, w) -> {
                SwitchBackend backend=Automation.backend(); if(backend!=null && backend.active()) backend.stop();
                try { store.delete(account.id); renderAccounts(); updateStatus(); }
                catch (Exception ignored) { toast("移除未成功，请重试"); }
            }).show();
    }
    private void useAccount(Account account) {
        SwitchBackend backend=Automation.backend(); if(backend!=null && backend.active()) backend.stop();
        if (getPackageManager().getLaunchIntentForPackage(Target.PACKAGE) == null) {
            new AlertDialog.Builder(this).setTitle("尚未安装小雅智能助手")
                .setMessage("请先安装你提供的官方小雅 App，再回来切换。")
                .setNegativeButton("返回", null).setPositiveButton("查看应用市场", (d, w) -> openStore()).show(); return;
        }
        if (!account.hasPassword()) {
            new AlertDialog.Builder(this).setTitle("此账号未保存密码")
                .setMessage("本次可打开小雅手动登录。需要系统自动填充时，请编辑此账号并保存密码。")
                .setNegativeButton("返回", null).setPositiveButton("打开小雅", (d, w) -> launchTarget()).show(); return;
        }
        try {
            store.prefer(account.id); renderAccounts();
            if (!autofillEnabled()) {
                showAutofillHelp(); return;
            }
            FillStatus.set(this, "首选账号已设置。请在小雅手动退出、进入密码登录页，从系统候选选择账号。");
            updateStatus(); launchTarget();
        } catch (Exception ignored) { toast("首选账号未能保存，请重试"); }
    }
    private boolean launchTarget() {
        Intent intent = getPackageManager().getLaunchIntentForPackage(Target.PACKAGE);
        if (intent == null) { toast("请先安装小雅智能助手"); return false; }
        try { FillStatus.begin(this, false); startActivity(intent); return true; }
        catch (Exception ignored) { toast("小雅未能打开，请检查应用是否已停用"); return false; }
    }
    private void startAutomatic(Account account) {
        if(!Automation.enhanced()) return;
        if(account.school.isEmpty() || !account.hasPassword()) {
            toast("请先编辑此账号，填写学校完整名称并保存密码"); edit(account); return;
        }
        SwitchBackend backend=Automation.backend();
        if(backend==null || !backend.connected()) { showAutomationHelp(); return; }
        if(getPackageManager().getLaunchIntentForPackage(Target.PACKAGE)==null) { toast("请先安装小雅智能助手"); return; }
        try {
            store.prefer(account.id); backend.start(this,store.find(account.id));
            if(!launchTarget()) backend.stop(); updateStatus();
        } catch(Exception ignored) { if(backend!=null) backend.stop(); toast("未能启动一键切号，请检查账号配置后重试"); }
    }
    private void showAutomationHelp() {
        if(!Automation.enhanced()) return;
        new AlertDialog.Builder(this).setTitle("启用可选一键切号辅助")
            .setMessage("无障碍是系统敏感授权，需你手动启用。“一键切号”才会开始识别小雅控件，尝试退出、选学校、填写和一次登录。未知页面和验证码暂停，浮条可停止。\n\n若提示外部来源限制，按手机提示进入本应用的“应用信息”解除受限设置，再回来启用“小雅可选切号辅助”。启用后回管家点击账号的一键切号。\n\n未启用时，普通账号管理和系统自动填充仍可用。首次请用你可验证的账号测试。")
            .setNegativeButton("暂不开启",null).setPositiveButton("打开系统无障碍设置",(d,w)-> {
                try { startActivity(new Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)); }
                catch(Exception ignored) { toast("请在手机设置搜索无障碍，找到“小雅可选切号辅助”"); }
            }).show();
    }
    private String diagnosticText() {
        return FillStatus.report(this, autofillEnabled(), getPackageManager().getLaunchIntentForPackage(Target.PACKAGE) != null)
            + "\n版本类型：" + (Automation.enhanced()?"可选增强":"普通")
            + (Automation.enhanced()?"\n增强阶段："+Automation.status():"");
    }
    private void showDiagnostics() {
        TextView report = text(diagnosticText(), 13, NAVY); report.setTextIsSelectable(true);
        report.setPadding(dp(18), dp(12), dp(18), dp(12));
        ScrollView scroll = new ScrollView(this); scroll.addView(report);
        AlertDialog dialog = new AlertDialog.Builder(this).setTitle("自动填充诊断（无账号密码）").setView(scroll)
            .setNegativeButton("关闭", null).setPositiveButton("复制诊断", (d, w) -> copyDiagnostics()).create();
        dialog.setOnShowListener(d -> dialog.getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE)); dialog.show();
    }
    private void copyDiagnostics() {
        ClipboardManager clipboard = getSystemService(ClipboardManager.class);
        if (clipboard == null) { toast("剪贴板不可用，可在查看诊断中选择文字"); return; }
        clipboard.setPrimaryClip(ClipData.newPlainText("小雅自动填充诊断", diagnosticText()));
        toast("诊断文字已复制，不含账号密码，可直接粘贴反馈");
    }
    private void openStore() { try { startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(Target.STORE_URL))); } catch (Exception ignored) { toast("请在手机应用市场搜索“小雅智能助手”"); } }
    private void showAutofillHelp() {
        new AlertDialog.Builder(this).setTitle("选择系统自动填充服务")
            .setMessage("在系统页面选择“小雅账号自动填充”。系统通常一次只使用一个自动填充服务，可能替换你当前的密码管理器；可随时在系统设置切回。\n\n本工具仅为官方小雅原生登录框和本机测试页提供候选，选择账号并确认后才解密填写。无需开启无障碍，退出和登录按钮由你点击。")
            .setNegativeButton("稍后", null).setPositiveButton("打开系统设置", (d, w) -> {
                try { startActivity(new Intent(Settings.ACTION_REQUEST_SET_AUTOFILL_SERVICE, Uri.parse("package:" + getPackageName()))); }
                catch (Exception ignored) { toast("请在系统设置搜索“自动填充服务”，选择“小雅账号自动填充”"); }
            }).show();
    }
    private void showHelp() {
        new AlertDialog.Builder(this).setTitle("手机端使用说明")
            .setMessage("普通模式：添加账号并保存密码，选择系统自动填充服务；选用并打开小雅，手动进入密码登录页，从系统候选选账号并确认填写，核对后手动登录。\n\n若无候选，返回复制诊断，无需截图。系统通常一次只选择一个自动填充服务，可随时切回原密码管理器。\n\n" + (Automation.enhanced()
                ? "增强模式：编辑账号补学校完整名称，手动启用可选辅助，再点账号的一键切号。程序尝试退出、选学校、填写和单次登录；验证码/未知页由你处理，3分钟超时或失败停止。学校和身份无法识别时需你核对后确认，浮条可随时停止。增强流程尚未真机验证。"
                : "普通包不包含无障碍控制组件。学校配置为可选，退出和登录由你操作。")
                + "\n\n普通与增强包同包名，可覆盖切换保留数据，不能同时安装；不要先卸载。")
            .setPositiveButton("知道了", null).show();
    }
    private EditText input(LinearLayout form, String hint, boolean secret) {
        EditText input = new EditText(this); input.setSingleLine(true); input.setTextSize(15); input.setHint(hint);
        input.setInputType(InputType.TYPE_CLASS_TEXT | (secret ? InputType.TYPE_TEXT_VARIATION_PASSWORD : InputType.TYPE_TEXT_VARIATION_NORMAL));
        input.setSaveEnabled(false);
        input.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO_EXCLUDE_DESCENDANTS); margin(form, input, 10); return input;
    }
    private int dp(int n) { return (int)(n * getResources().getDisplayMetrics().density + .5f); }
    private LinearLayout column() { LinearLayout l = new LinearLayout(this); l.setOrientation(LinearLayout.VERTICAL); return l; }
    private LinearLayout row() { LinearLayout l = new LinearLayout(this); l.setOrientation(LinearLayout.HORIZONTAL); return l; }
    private LinearLayout panel() {
        LinearLayout l = column(); l.setPadding(dp(16), dp(14), dp(16), dp(14)); l.setBackground(tinted(Color.WHITE, 16)); return l;
    }
    private GradientDrawable tinted(int color, int radius) { GradientDrawable d = new GradientDrawable(); d.setColor(color); d.setCornerRadius(dp(radius)); return d; }
    private TextView text(String value, int size, int color) { TextView t = new TextView(this); t.setText(value); t.setTextSize(size); t.setTextColor(color); return t; }
    private Button button(String title, Runnable action) {
        Button b = new Button(this); b.setText(title); b.setTextSize(13); b.setAllCaps(false); b.setMinHeight(dp(48));
        b.setOnClickListener(v -> action.run()); return b;
    }
    private LinearLayout.LayoutParams weight() { LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(0, -2, 1); p.setMargins(dp(2), 0, dp(2), 0); return p; }
    private void margin(LinearLayout parent, View child, int top) {
        LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(-1, -2); p.topMargin = dp(top); parent.addView(child, p);
    }
    private void toast(String text) { Toast.makeText(this, text, Toast.LENGTH_LONG).show(); }
}
