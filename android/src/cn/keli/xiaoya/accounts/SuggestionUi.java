package cn.keli.xiaoya.accounts;

import android.app.PendingIntent;
import android.app.slice.Slice;
import android.app.slice.SliceSpec;
import android.content.Context;
import android.content.Intent;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.service.autofill.Dataset;
import android.service.autofill.Field;
import android.service.autofill.FillRequest;
import android.service.autofill.FillResponse;
import android.service.autofill.InlinePresentation;
import android.service.autofill.Presentations;
import android.view.inputmethod.InlineSuggestionsRequest;
import android.widget.RemoteViews;
import android.widget.inline.InlinePresentationSpec;
import java.util.Collections;
import java.util.List;
import java.util.regex.Pattern;

/** Provides all supported system surfaces. Contains masked labels only, never credentials. */
public final class SuggestionUi {
    private final Context context;
    private final FillRequest request;
    public boolean inlineRequested, dialogProvided;
    public int inlineCount;
    public SuggestionUi(Context context, FillRequest request) {
        this.context = context; this.request = request;
        if (Build.VERSION.SDK_INT >= 30) inlineRequested = Api30.requested(request);
    }
    public static RemoteViews menu(Context context, String title, String detail) {
        RemoteViews view = new RemoteViews(context.getPackageName(), R.layout.autofill_candidate);
        view.setTextViewText(R.id.candidate_title, title);
        view.setTextViewText(R.id.candidate_detail, detail);
        return view;
    }
    public Dataset candidate(NativeForm form, Account account, boolean preferred, PendingIntent authentication, int index) {
        String title = (preferred ? "首选 · " : "") + account.name;
        String detail = account.maskedUsername() + " · 点此确认填写";
        RemoteViews menu = menu(context, title, detail);
        if (Build.VERSION.SDK_INT >= 33) return Api33.candidate(this, form, account.id, title, detail, menu, authentication, index);
        if (Build.VERSION.SDK_INT >= 30) return Api30.candidate(this, form, account.id, title, detail, menu, authentication, index);
        return new Dataset.Builder(menu).setId(account.id)
            .setValue(form.usernameId(), null, Pattern.compile(".*"))
            .setValue(form.passwordId(), null, Pattern.compile(".*"))
            .setAuthentication(authentication.getIntentSender()).build();
    }
    public void configure(FillResponse.Builder builder, NativeForm form) {
        if (Build.VERSION.SDK_INT >= 33) {
            Api33.configure(context, builder, form);
            dialogProvided = true;
        }
    }
    // Keep references to newer platform types behind SDK-guarded nested classes on Android 9/10.
    private static final class Api30 {
        static final String VERSION = "androidx.autofill.inline.ui.version:v1";
        static boolean requested(FillRequest request) { return request.getInlineSuggestionsRequest() != null; }
        static InlinePresentation inline(SuggestionUi ui, String title, String detail, int index) {
            try {
                InlineSuggestionsRequest request = ui.request.getInlineSuggestionsRequest();
                if (request == null || index >= request.getMaxSuggestionCount()) return null;
                List<InlinePresentationSpec> specs = request.getInlinePresentationSpecs();
                if (specs.isEmpty()) return null;
                InlinePresentationSpec spec = specs.get(Math.min(index, specs.size() - 1));
                Bundle style = spec.getStyle();
                List<String> versions = style.getStringArrayList("androidx.autofill.inline.ui.version:key");
                if (versions == null || !versions.contains(VERSION)) return null;
                Intent attributionIntent = new Intent(ui.context, MainActivity.class);
                PendingIntent attribution = PendingIntent.getActivity(ui.context, 600,
                    attributionIntent, PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
                // Public AndroidX inline UI v1 wire format. Native Slice only; no password values.
                Slice.Builder slice = new Slice.Builder(Uri.parse("inline.slice"), new SliceSpec(VERSION, 1));
                slice.addText(title, null, Collections.singletonList("inline_title"));
                slice.addText(detail, null, Collections.singletonList("inline_subtitle"));
                slice.addText("小雅账号，点此确认填写", null, Collections.singletonList("inline_content_description"));
                Slice attributionSlice = new Slice.Builder(slice)
                    .addHints(Collections.singletonList("inline_attribution")).build();
                slice.addAction(attribution, attributionSlice, null);
                InlinePresentation presentation = new InlinePresentation(slice.build(), spec, false);
                ui.inlineCount++;
                return presentation;
            } catch (RuntimeException ignored) {
                // An unsupported IME style must not discard the menu/dialog candidate.
                return null;
            }
        }
        static Dataset candidate(SuggestionUi ui, NativeForm form, String id, String title, String detail,
                RemoteViews menu, PendingIntent auth, int index) {
            InlinePresentation inline = inline(ui, title, detail, index);
            Dataset.Builder builder = new Dataset.Builder(menu).setId(id).setAuthentication(auth.getIntentSender());
            if (inline == null) {
                builder.setValue(form.usernameId(), null, Pattern.compile(".*"));
                builder.setValue(form.passwordId(), null, Pattern.compile(".*"));
            } else {
                builder.setValue(form.usernameId(), null, Pattern.compile(".*"), menu, inline);
                builder.setValue(form.passwordId(), null, Pattern.compile(".*"), menu, inline);
            }
            return builder.build();
        }
    }
    private static final class Api33 {
        static Dataset candidate(SuggestionUi ui, NativeForm form, String id, String title, String detail,
                RemoteViews menu, PendingIntent auth, int index) {
            InlinePresentation inline = Api30.inline(ui, title, detail, index);
            Presentations.Builder presentations = new Presentations.Builder()
                .setMenuPresentation(menu).setDialogPresentation(menu);
            if (inline != null) presentations.setInlinePresentation(inline);
            Field field = new Field.Builder().setFilter(Pattern.compile(".*"))
                .setPresentations(presentations.build()).build();
            return new Dataset.Builder().setId(id).setField(form.usernameId(), field).setField(form.passwordId(), field)
                .setAuthentication(auth.getIntentSender()).build();
        }
        static void configure(Context context, FillResponse.Builder builder, NativeForm form) {
            builder.setFillDialogTriggerIds(form.usernameId(), form.passwordId());
            builder.setDialogHeader(menu(context, "选择小雅账号", "选择后确认填写；登录由你操作"));
        }
    }
}
