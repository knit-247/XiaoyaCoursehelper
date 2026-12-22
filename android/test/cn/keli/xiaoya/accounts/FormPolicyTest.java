package cn.keli.xiaoya.accounts;

import java.util.Arrays;
import java.util.ArrayList;
import java.util.List;

public final class FormPolicyTest {
    private static int tests;
    private static FormPolicy.Field field(int n, String id, String hint, String[] hints, int type, boolean focus) {
        return new FormPolicy.Field(n, id, hint, hints, type, focus, true);
    }
    private static List<FormPolicy.Field> standard() {
        return new ArrayList<>(Arrays.asList(field(0, "login_account", "账号", null, 1, true), field(1, "login_password", "密码", null, 129, false)));
    }
    private static FormPolicy.Match match(List<FormPolicy.Field> fields) {
        return FormPolicy.match(Target.PACKAGE, "LoginActivity", false, fields, false);
    }
    private static void check(boolean ok) { if (!ok) throw new AssertionError("unexpected policy result"); }
    private static void test(String name, Runnable run) { run.run(); tests++; System.out.println("PASS " + name); }
    public static void main(String[] args) {
        test("API36 prefetch with account password school and no focus supplies protected candidate IDs", () -> {
            List<FormPolicy.Field> fields=Arrays.asList(field(0,"school","学校",null,1,false),
                field(1,"account","登录账号",null,1,false),field(2,"password","密码",null,129,false));
            FormPolicy.Match initial=match(fields);
            if (!initial.valid()) throw new AssertionError("PREFETCH_WITHOUT_FOCUS_REJECTED");
            check(initial.username==1 && initial.password==2);
            check(FillDiagnostics.reason(initial.reason).equals(initial.reason));
        });
        test("native login returns distinct username and password", () -> {
            FormPolicy.Match m = match(standard()); check(m.valid() && m.username == 0 && m.password == 1);
        });
        test("other packages never receive suggestions", () -> check(!FormPolicy.match("com.example.other", "LoginActivity", false, standard(), true).valid()));
        test("browser denied even with matching field names", () -> check(!FormPolicy.match("com.android.chrome", "Browser", false, standard(), true).valid()));
        test("manager account editor is not a fill destination", () -> check(!FormPolicy.match(Target.HELPER_PACKAGE, Target.HELPER_PACKAGE + ".MainActivity", false, standard(), true).valid()));
        test("only explicit internal test activity is allowed", () -> check(FormPolicy.match(Target.HELPER_PACKAGE, Target.TEST_ACTIVITY, false, standard(), true).valid()));
        test("test activity name in another package is denied", () -> check(!FormPolicy.match("com.fake", Target.TEST_ACTIVITY, false, standard(), true).valid()));
        test("web authentication refused until domain is adapted", () -> check(!FormPolicy.match(Target.PACKAGE, "LoginActivity", true, standard(), true).valid()));
        test("two password fields are ambiguous", () -> { List<FormPolicy.Field> f=standard(); f.add(field(2,"password2","",null,129,false)); check(!match(f).valid()); });
        test("two username candidates are ambiguous", () -> { List<FormPolicy.Field> f=standard(); f.add(field(2,"email","邮箱",null,1,false)); check(!match(f).valid()); });
        test("password is required", () -> { List<FormPolicy.Field> f=standard(); f.remove(1); check(!match(f).valid()); });
        test("username is required", () -> { List<FormPolicy.Field> f=standard(); f.remove(0); check(!match(f).valid()); });
        test("one plain text field can be username without hints", () -> check(match(Arrays.asList(field(0,"","",null,1,true),field(1,"","",null,129,false))).valid()));
        test("multiple unlabeled fields are not guessed", () -> check(!match(Arrays.asList(field(0,"","",null,1,true),field(1,"","",null,1,false),field(2,"","",null,129,false))).valid()));
        test("autofill hints support fields without readable ids", () -> check(match(Arrays.asList(field(0,"","",new String[]{"username"},1,true),field(1,"","",new String[]{"password"},1,false))).valid()));
        test("phone account hint is supported", () -> check(match(Arrays.asList(field(0,"","",new String[]{"phone"},3,true),field(1,"","",null,129,false))).valid()));
        test("newPassword hint blocks registration", () -> check(!match(Arrays.asList(field(0,"account","",null,1,true),field(1,"pass","",new String[]{"newPassword"},129,false))).valid()));
        test("confirmation password blocks entire page", () -> { List<FormPolicy.Field> f=standard(); f.add(field(2,"confirm","确认密码",null,129,false)); check(!match(f).valid()); });
        test("OTP field is not an account candidate", () -> check(!match(Arrays.asList(field(0,"captcha","验证码",null,1,true),field(1,"password","",null,129,false))).valid()));
        test("password login can coexist with unfocused captcha", () -> { List<FormPolicy.Field> f=standard(); f.add(field(2,"captcha","验证码",null,1,false)); check(match(f).valid()); });
        test("focused captcha never receives credential suggestions", () -> check(!match(Arrays.asList(field(0,"account","",null,1,false),field(1,"password","",null,129,false),field(2,"otp","验证码",null,1,true))).valid()));
        test("focus outside login fields does not trigger suggestions", () -> check(!match(Arrays.asList(field(0,"account","",null,1,false),field(1,"password","",null,129,false),field(2,"search","搜索",null,1,true))).valid()));
        test("password focus also produces account selection", () -> check(match(Arrays.asList(field(0,"account","",null,1,false),field(1,"password","",null,129,true))).valid()));
        test("no-focus prefetch and manual requests both accept only a complete unique login pair", () -> {
            List<FormPolicy.Field> f=Arrays.asList(field(0,"account","",null,1,false),field(1,"password","",null,129,false));
            check(match(f).valid()); check(FormPolicy.match(Target.PACKAGE,"Login",false,f,true).valid());
            check(!FormPolicy.match("com.example.other","Login",false,f,false).valid());
            check(!FormPolicy.match(Target.PACKAGE,"Login",true,f,false).valid());
            check(!match(Arrays.asList(field(0,"password","",null,129,false))).valid());
        });
        test("disabled password field not filled", () -> check(!match(Arrays.asList(field(0,"account","",null,1,true),new FormPolicy.Field(1,"password","",null,129,false,false))).valid()));
        test("duplicate focus rejected", () -> check(!match(Arrays.asList(field(0,"account","",null,1,true),field(1,"password","",null,129,true))).valid()));
        test("visible-password input type is treated as a password", () -> check(match(Arrays.asList(field(0,"account","",null,1,true),field(1,"","",null,145,false))).valid()));
        test("numeric password input type recognized", () -> check(match(Arrays.asList(field(0,"account","",null,1,true),field(1,"","",null,18,false))).valid()));
        test("null metadata handled without guessing missing form", () -> check(!match(Arrays.asList(field(0,null,null,null,0,true))).valid()));
        test("masked account label does not contain full mobile number", () -> check(new Account("id","name","13800138000","cipher",0).maskedUsername().equals("13••••00")));
        test("old account constructor keeps historical time without fill time", () -> { Account a=new Account("id","n","u","cipher",123); check(a.lastConfirmed==123 && a.lastFilled==0); });
        test("diagnostic export removes arbitrary secret-bearing status", () -> {
            String leak="password=NOT_A_REAL_SECRET account=example";
            String report=FillDiagnostics.section(false,100,1,200,"REJECTED",leak,2,0);
            check(!report.contains(leak) && !report.contains("NOT_A_REAL_SECRET"));
        });
        test("diagnostic export retains fixed rejection evidence", () -> {
            String reason="当前为网页认证，本版尚未适配该登录域";
            String report=FillDiagnostics.section(false,100,1,200,"REJECTED",reason,2,0);
            check(report.contains(reason) && report.contains("表单识别未通过") && report.contains("【小雅】"));
        });
        test("test page trace remains explicitly separate from target trace", () -> {
            String report=FillDiagnostics.section(true,100,1,200,"RETURNED","",2,1);
            check(report.contains("【内置测试页】") && !report.contains("【小雅】")
                && report.contains("不代表登录成功") && FillDiagnostics.phase("unknown private value")==FillDiagnostics.Phase.WAITING);
        });
        System.out.println("FORM_POLICY_TESTS_PASSED " + tests);
    }
}
