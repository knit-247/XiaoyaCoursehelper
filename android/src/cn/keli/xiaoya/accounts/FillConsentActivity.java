package cn.keli.xiaoya.accounts;

import android.app.Activity;
import android.app.AlertDialog;
import android.app.assist.AssistStructure;
import android.content.Intent;
import android.os.Bundle;
import android.service.autofill.Dataset;
import android.view.WindowManager;
import android.view.autofill.AutofillManager;
import android.view.autofill.AutofillValue;
import android.widget.RemoteViews;
import android.widget.Toast;

/** Explicit, non-exported authentication UI. No password is rendered or placed in its launch intent. */
public final class FillConsentActivity extends Activity {
    private NativeForm form;
    private Account account;
    private String accountId;
    private boolean returned;
    @Override public void onCreate(Bundle saved) {
        super.onCreate(saved);
        setResult(RESULT_CANCELED);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        try {
            AssistStructure structure = getIntent().getParcelableExtra(AutofillManager.EXTRA_ASSIST_STRUCTURE);
            form = new NativeForm(structure, true);
            if (!form.match.valid() || !form.packageName.equals(getIntent().getStringExtra("targetPackage"))
                    || !form.activityName.equals(getIntent().getStringExtra("targetActivity"))) {
                if (FormPolicy.allowed(form.packageName, form.activityName))
                    FillStatus.result(this, form.isTest(), FillDiagnostics.Phase.ERROR, form.match.reason, form.fieldCount(), 0);
                FillStatus.set(this, "当前表单未能复核，请返回登录页重新请求填充");
                finish(); return;
            }
            accountId = getIntent().getStringExtra("accountId");
            account = new AccountStore(this).find(accountId);
            if (!account.hasPassword()) { finish(); return; }
            FillStatus.result(this, form.isTest(), FillDiagnostics.Phase.CONFIRMATION, form.match.reason, form.fieldCount(), 1);
            new AlertDialog.Builder(this).setTitle(form.isTest() ? "填写到本机测试页" : "填写到小雅智能助手")
                .setMessage("所选账号：" + account.name + "\n" + account.maskedUsername()
                    + "\n\n确认后向当前账号框、密码框提供资料。填写后请自行核对，并手动点击登录。")
                .setNegativeButton("取消", (d, w) -> cancel())
                .setPositiveButton("确认填写", (d, w) -> fill())
                .setOnCancelListener(d -> cancel()).show().getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        } catch (Exception ignored) {
            if (form != null && FormPolicy.allowed(form.packageName, form.activityName))
                FillStatus.result(this, form.isTest(), FillDiagnostics.Phase.ERROR, "", form.fieldCount(), 0);
            FillStatus.set(this, "填写确认未能打开，请返回管家检查账号后重试"); finish();
        }
    }
    private void cancel() {
        if (form != null && FormPolicy.allowed(form.packageName, form.activityName))
            FillStatus.result(this, form.isTest(), FillDiagnostics.Phase.CANCELLED, "", form.fieldCount(), 0);
        finish();
    }
    private void fill() {
        if (returned) return;
        returned = true;
        try {
            AccountStore store = new AccountStore(this);
            Account current = store.find(accountId);
            if (!current.username.equals(account.username) || !current.encryptedPassword.equals(account.encryptedPassword)) {
                FillStatus.result(this, form.isTest(), FillDiagnostics.Phase.ERROR, "", form.fieldCount(), 0);
                Toast.makeText(this, "账号资料已改变，请重新选择", Toast.LENGTH_LONG).show(); finish(); return;
            }
            String password = new Vault().decrypt(current);
            if (password.isEmpty()) { finish(); return; }
            RemoteViews view = new RemoteViews(getPackageName(), android.R.layout.simple_list_item_1);
            view.setTextViewText(android.R.id.text1, current.name + " · " + current.maskedUsername());
            Dataset dataset = new Dataset.Builder(view)
                .setValue(form.usernameId(), AutofillValue.forText(current.username))
                .setValue(form.passwordId(), AutofillValue.forText(password)).build();
            Intent result = new Intent().putExtra(AutofillManager.EXTRA_AUTHENTICATION_RESULT, dataset);
            setResult(RESULT_OK, result);
            FillStatus.result(this, form.isTest(), FillDiagnostics.Phase.RETURNED, form.match.reason, form.fieldCount(), 1);
            FillStatus.set(this, form.isTest() ? "已向测试页返回填写资料；请检查输入框" : "已向小雅返回填写资料；请核对后手动点击登录，登录结果由小雅显示");
            // This is a request timestamp, never proof of login or delivery by Android.
            if (!form.isTest()) {
                try { store.filled(accountId); } catch (Exception ignored) { }
            }
        } catch (Exception ignored) {
            FillStatus.result(this, form.isTest(), FillDiagnostics.Phase.ERROR, "", form.fieldCount(), 0);
            FillStatus.set(this, "密码无法解密或填写资料无法返回，请编辑账号重新保存密码后重试");
            Toast.makeText(this, "填写未完成，请返回管家检查账号", Toast.LENGTH_LONG).show();
        }
        finish();
    }
}
