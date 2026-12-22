package cn.keli.xiaoya.accounts;

import android.app.PendingIntent;
import android.app.assist.AssistStructure;
import android.content.ComponentName;
import android.content.Intent;
import android.net.Uri;
import android.os.Build;
import android.os.CancellationSignal;
import android.service.autofill.AutofillService;
import android.service.autofill.FillCallback;
import android.service.autofill.FillContext;
import android.service.autofill.FillRequest;
import android.service.autofill.FillResponse;
import android.service.autofill.SaveCallback;
import android.service.autofill.SaveRequest;
import java.util.List;
import java.util.UUID;

public final class AccountAutofillService extends AutofillService {
    @Override public void onFillRequest(FillRequest request, CancellationSignal cancellation, FillCallback callback) {
        if (cancellation.isCanceled()) return;
        // The active UI controller fills directly; do not cover it with an Autofill picker.
        if (Automation.active()) { callback.onSuccess(null); return; }
        FillResponse response = null;
        boolean handled = false;
        boolean test = false;
        int fields = 0;
        try {
            List<FillContext> contexts = request.getFillContexts();
            if (!contexts.isEmpty()) {
                AssistStructure structure = contexts.get(contexts.size() - 1).getStructure();
                ComponentName component = structure == null ? null : structure.getActivityComponent();
                // No database access or status writes for unrelated applications.
                if (component != null && FormPolicy.allowed(component.getPackageName(), component.getClassName())) {
                    handled = true;
                    test = Target.HELPER_PACKAGE.equals(component.getPackageName());
                    // Record the actual callback before parsing; a parse exception must not look like no request.
                    FillStatus.received(this, test);
                    NativeForm form = new NativeForm(structure, (request.getFlags() & FillRequest.FLAG_MANUAL_REQUEST) != 0);
                    fields = form.fieldCount();
                    FillStatus.result(this, test, form.match.valid() ? FillDiagnostics.Phase.RECEIVED : FillDiagnostics.Phase.REJECTED,
                        form.match.reason, fields, 0);
                    FillStatus.set(this, form.match.reason);
                    if (form.match.valid()) {
                        AccountStore store = new AccountStore(this);
                        List<Account> accounts = store.all();
                        String preferred = store.preferredId();
                        accounts.sort((a, b) -> Boolean.compare(b.id.equals(preferred), a.id.equals(preferred)));
                        FillResponse.Builder builder = new FillResponse.Builder();
                        SuggestionUi ui = new SuggestionUi(this, request);
                        int count = 0;
                        for (Account account : accounts) {
                            if (!account.hasPassword() || count >= 20) continue;
                            Intent intent = new Intent(this, FillConsentActivity.class)
                                .setData(Uri.parse("xiaoya-autofill://confirm/" + UUID.randomUUID()))
                                .putExtra("accountId", account.id)
                                .putExtra("targetPackage", form.packageName)
                                .putExtra("targetActivity", form.activityName)
                                .addFlags(Intent.FLAG_ACTIVITY_EXCLUDE_FROM_RECENTS);
                            // Keep the per-request intent usable after a person cancels confirmation.
                            int flags = PendingIntent.FLAG_CANCEL_CURRENT;
                            if (Build.VERSION.SDK_INT >= 31) flags |= PendingIntent.FLAG_MUTABLE;
                            PendingIntent authentication = PendingIntent.getActivity(this, 0, intent, flags);
                            // No plaintext credentials in suggestions; decrypt only after confirmation.
                            builder.addDataset(ui.candidate(form, account, account.id.equals(preferred), authentication, count));
                            count++;
                        }
                        if (count > 0) {
                            ui.configure(builder, form);
                            response = builder.build();
                            FillStatus.surfaces(this, test, ui.inlineRequested, ui.inlineCount, ui.dialogProvided);
                            FillStatus.result(this, test, FillDiagnostics.Phase.CANDIDATES, form.match.reason, fields, count);
                            FillStatus.set(this, (form.isTest() ? "测试页" : "小雅") + "：已提供账号候选，请选择并确认填写");
                        } else {
                            FillStatus.result(this, test, FillDiagnostics.Phase.NO_ACCOUNTS, form.match.reason, fields, 0);
                            FillStatus.set(this, "没有可填充的账号，请先添加账号并保存密码");
                        }
                    }
                }
            }
        } catch (Exception ignored) {
            // Return no data rather than letting malformed structures or unavailable storage crash the service.
            if (handled) {
                FillStatus.result(this, test, FillDiagnostics.Phase.ERROR, "", fields, 0);
                FillStatus.set(this, "填充服务未能读取本机账号或建立候选，请返回管家检查资料后重试");
            }
        }
        if (!cancellation.isCanceled()) {
            try {
                callback.onSuccess(response);
                if (handled && response != null) FillStatus.responseReturned(this, test);
            } catch (RuntimeException ignored) {
                if (handled) FillStatus.result(this, test, FillDiagnostics.Phase.ERROR, "", fields, 0);
            }
        }
        else if (handled) FillStatus.result(this, test, FillDiagnostics.Phase.CANCELLED, "", fields, 0);
    }
    @Override public void onSaveRequest(SaveRequest request, SaveCallback callback) {
        // No SaveInfo is advertised, and credentials entered in other apps are never imported.
        callback.onSuccess();
    }
}
