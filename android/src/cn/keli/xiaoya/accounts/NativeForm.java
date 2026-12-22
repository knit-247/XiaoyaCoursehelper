package cn.keli.xiaoya.accounts;

import android.app.assist.AssistStructure;
import android.content.ComponentName;
import android.view.View;
import android.view.autofill.AutofillId;
import java.util.ArrayList;
import java.util.List;

/** Does not read ViewNode.getText()/getAutofillValue() or retain the structure. */
public final class NativeForm {
    public String packageName = "", activityName = "";
    public FormPolicy.Match match;
    private final List<AutofillId> ids = new ArrayList<>();
    private final List<FormPolicy.Field> fields = new ArrayList<>();
    private boolean web, truncated;
    private int visited;
    public NativeForm(AssistStructure structure, boolean manual) {
        if (structure != null) {
            ComponentName component = structure.getActivityComponent();
            if (component != null) { packageName = component.getPackageName(); activityName = component.getClassName(); }
            if (FormPolicy.allowed(packageName, activityName)) {
                for (int i = 0; i < structure.getWindowNodeCount(); i++) collect(structure.getWindowNodeAt(i).getRootViewNode(), 0);
            }
        }
        match = FormPolicy.match(packageName, activityName, web, fields, manual);
        if (truncated) match = new FormPolicy.Match(-1, -1, "页面结构过大，未提供填充");
    }
    private void collect(AssistStructure.ViewNode node, int depth) {
        if (node == null) return;
        if (depth > 40 || ++visited > 1000) { truncated = true; return; }
        if (node.getWebDomain() != null && !node.getWebDomain().isEmpty()) web = true;
        if (node.getVisibility() != View.VISIBLE) return;
        AutofillId id = node.getAutofillId();
        if (id != null && node.getAutofillType() == View.AUTOFILL_TYPE_TEXT) {
            int token = ids.size(); ids.add(id);
            fields.add(new FormPolicy.Field(token, node.getIdEntry(), node.getHint(), node.getAutofillHints(),
                node.getInputType(), node.isFocused(), node.isEnabled()));
        }
        for (int i = 0; i < node.getChildCount() && !truncated; i++) collect(node.getChildAt(i), depth + 1);
    }
    public AutofillId usernameId() { return ids.get(match.username); }
    public AutofillId passwordId() { return ids.get(match.password); }
    public boolean isTest() { return Target.HELPER_PACKAGE.equals(packageName); }
    public int fieldCount() { return fields.size(); }
}
