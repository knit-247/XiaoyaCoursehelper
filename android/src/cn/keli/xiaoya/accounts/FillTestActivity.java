package cn.keli.xiaoya.accounts;

import android.app.Activity;
import android.os.Bundle;
import android.text.InputType;
import android.view.View;
import android.view.WindowManager;
import android.view.autofill.AutofillManager;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.TextView;

/** Local form only: no login, network, or form values in logs or preferences. */
public final class FillTestActivity extends Activity {
    @Override public void onCreate(Bundle saved) {
        super.onCreate(saved);
        if (saved == null) FillStatus.begin(this, true);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        LinearLayout page = new LinearLayout(this); page.setOrientation(LinearLayout.VERTICAL);
        int pad = (int)(24 * getResources().getDisplayMetrics().density);
        page.setPadding(pad, pad, pad, pad);
        page.setOnApplyWindowInsetsListener((v, insets) -> {
            v.setPadding(pad, pad + insets.getSystemWindowInsetTop(), pad, pad + insets.getSystemWindowInsetBottom());
            return insets;
        });
        TextView title = new TextView(this); title.setText("系统自动填充测试"); title.setTextSize(24); page.addView(title);
        TextView explanation = new TextView(this);
        explanation.setText("先在系统选择“小雅账号自动填充”，并在管家保存至少一个带密码的账号。\n\n点击输入框或“请求填充”，从系统候选选择账号，确认后检查这两个框。这里只验证系统填充，不会登录小雅，也不记录输入内容。");
        page.addView(explanation);
        EditText username = new EditText(this); username.setId(R.id.test_username);
        username.setSingleLine(true); username.setHint("登录账号"); username.setInputType(InputType.TYPE_CLASS_TEXT);
        username.setAutofillHints(View.AUTOFILL_HINT_USERNAME); username.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_YES);
        username.setSaveEnabled(false); page.addView(username);
        EditText password = new EditText(this); password.setId(R.id.test_password);
        password.setSingleLine(true); password.setHint("密码");
        password.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
        password.setAutofillHints(View.AUTOFILL_HINT_PASSWORD); password.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_YES);
        password.setSaveEnabled(false); page.addView(password);
        Button request = new Button(this); request.setText("请求填充");
        request.setOnClickListener(v -> { username.requestFocus(); AutofillManager m = getSystemService(AutofillManager.class); if (m != null) m.requestAutofill(username); }); page.addView(request);
        Button clear = new Button(this); clear.setText("清空并重试");
        clear.setOnClickListener(v -> { AutofillManager m = getSystemService(AutofillManager.class); if (m != null) m.cancel(); username.setText(""); password.setText(""); }); page.addView(clear);
        Button back = new Button(this); back.setText("返回管家"); back.setOnClickListener(v -> finish()); page.addView(back);
        setContentView(page);
    }
}
