package cn.keli.xiaoya.accounts;

import android.os.Bundle;
import android.view.accessibility.AccessibilityNodeInfo;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;

/** Target-package nodes only. No coordinates, screenshots, password text reads, or generic dialog confirmation. */
public final class SwitchScreen {
    public final SwitchFacts facts=new SwitchFacts();
    public final int windowId;
    private final List<AccessibilityNodeInfo> nodes=new ArrayList<>();
    private AccessibilityNodeInfo user, pass, school, query;
    private final String targetSchool;
    public SwitchScreen(AccessibilityNodeInfo root, Account account) {
        windowId=root==null ? -1 : root.getWindowId(); targetSchool=account.school;
        if(root==null) return;
        facts.packageName=s(root.getPackageName());
        if(!Target.PACKAGE.equals(facts.packageName)) return;
        collect(root,0);
        List<AccessibilityNodeInfo> passwords=new ArrayList<>(), users=new ArrayList<>(), plain=new ArrayList<>();
        for(AccessibilityNodeInfo n:nodes) {
            if(!n.isEditable() || !n.isEnabled()) continue;
            String hint=s(n.getHintText()), id=id(n);
            if(hint.contains("新密码") || hint.contains("确认密码") || hint.contains("再次输入")
                || id.contains("new_password") || id.contains("confirm_password")) facts.unsafeForm=true;
            if(n.isPassword() || id.contains("password") || id.contains("passwd") || hint.equals("密码") || hint.contains("输入密码")) passwords.add(n);
            else if(hint.contains("验证码") || id.contains("captcha") || id.contains("verify") || id.contains("otp")) facts.challenge=true;
            else if(id.contains("school") || hint.contains("学校")) {
                school=n;
                if(hint.contains("搜索") || id.contains("search")) query=n;
            } else {
                plain.add(n);
                if(hint.contains("账号") || hint.contains("用户名") || hint.contains("手机号") || hint.contains("学号")
                    || id.contains("account") || id.contains("username") || id.contains("phone") || id.contains("student")) users.add(n);
                if(hint.contains("搜索")) query=n;
            }
        }
        if(passwords.size()==1) pass=passwords.get(0);
        if(users.size()==1) user=users.get(0);
        else if(users.isEmpty() && plain.size()==1) user=plain.get(0);
        if(school==null) school=button("请选择学校","选择学校");
        if(school==null && !targetSchool.isEmpty()) {
            List<AccessibilityNodeInfo> labels=new ArrayList<>();
            for(AccessibilityNodeInfo n:nodes) if(targetSchool.equals(label(n).trim()) && clickable(n)!=null) labels.add(n);
            if(labels.size()==1) school=labels.get(0);
        }
        facts.loginForm=user!=null && pass!=null;
        facts.usernameMatches=user!=null && account.username.equals(s(user.getText()).trim());
        facts.loginButton=button("登录","登 录")!=null;
        facts.passwordMode=button("账号密码登录","密码登录","使用密码登录","账号登录")!=null;
        facts.myTab=button("我的","我")!=null;
        facts.settings=button("设置","系统设置")!=null;
        facts.logout=button("退出登录","退出当前账号","切换账号")!=null;
        facts.logoutDialog=has("取消") && (contains("是否退出") || contains("确定退出") || contains("确定要退出")
            || contains("确认退出") || contains("是否要退出")) && confirmation()!=null;
        facts.schoolEntry=facts.loginForm && school!=null && clickable(school)!=null;
        facts.schoolSelected=facts.loginForm && school!=null && targetSchool.equals(label(school).trim());
        if(facts.loginForm && school!=null) {
            String value=label(school).trim();
            facts.schoolMismatch=!value.isEmpty() && !value.contains("选择学校") && !value.contains("搜索学校") && !value.equals(targetSchool);
        }
        facts.schoolPicker=!facts.loginForm && (contains("选择学校") || contains("搜索学校") || contains("搜索院校"));
        facts.schoolSearch=facts.schoolPicker && query!=null;
        if(facts.schoolPicker && query==null) {
            List<AccessibilityNodeInfo> edits=new ArrayList<>();
            for(AccessibilityNodeInfo n:nodes) if(n.isEditable() && !n.isPassword() && n.isEnabled()) edits.add(n);
            if(edits.size()==1) { query=edits.get(0); facts.schoolSearch=true; }
        }
        facts.schoolOption=facts.schoolPicker && !targetSchool.isEmpty() && button(targetSchool)!=null;
        facts.challenge|=contains("拖动滑块") || contains("滑动验证") || contains("请完成验证") || contains("安全验证");
        facts.loginError=contains("密码错误") || contains("账号或密码错误") || contains("用户名或密码错误")
            || contains("账号不存在") || contains("登录失败") || contains("账号已被锁定") || contains("密码不正确") || contains("账号或密码有误");
        facts.unsafeForm|=contains("重置密码") || contains("确认密码") || contains("设置新密码") || contains("注册账号");
        int tabs=(has("首页")?1:0)+(has("我的")?1:0)+(has("消息")?1:0)+(has("我的课程")?1:0);
        facts.home=!facts.loginForm && tabs>=2;
        facts.tenantMatches=!targetSchool.isEmpty() && has(targetSchool);
        for(AccessibilityNodeInfo n:nodes) {
            if(n.isEditable() || n.isPassword()) continue;
            String id=id(n);
            if(account.username.equals(label(n).trim()) && (id.contains("account") || id.contains("username")
                || id.contains("phone") || id.contains("student_id") || id.contains("student_number"))) facts.identityMatches=true;
        }
    }
    private static String s(CharSequence value) { return value==null?"":value.toString(); }
    private String id(AccessibilityNodeInfo n) { return s(n.getViewIdResourceName()).toLowerCase(Locale.ROOT); }
    private String label(AccessibilityNodeInfo n) {
        if(n.isPassword() || n==pass || id(n).contains("password") || id(n).contains("passwd")) return "";
        String text=s(n.getText()); return text.isEmpty()?s(n.getContentDescription()):text;
    }
    private void collect(AccessibilityNodeInfo n,int depth) {
        if(n==null || depth>32 || nodes.size()>=600) return;
        if(n.isVisibleToUser() && Target.PACKAGE.equals(s(n.getPackageName()))) nodes.add(n);
        for(int i=0;i<n.getChildCount() && nodes.size()<600;i++) collect(n.getChild(i),depth+1);
    }
    private static String norm(String text) { return text.replaceAll("\\s+",""); }
    private boolean has(String text) { for(AccessibilityNodeInfo n:nodes) if(norm(label(n)).equals(norm(text))) return true; return false; }
    private boolean contains(String text) { for(AccessibilityNodeInfo n:nodes) if(label(n).contains(text)) return true; return false; }
    private AccessibilityNodeInfo clickable(AccessibilityNodeInfo n) {
        for(int i=0;n!=null && i<4;i++,n=n.getParent()) {
            if(!Target.PACKAGE.equals(s(n.getPackageName()))) return null;
            if(n.isClickable() && n.isVisibleToUser() && n.isEnabled()) return n;
        }
        return null;
    }
    private AccessibilityNodeInfo button(String... labels) {
        for(String target:labels) {
            List<AccessibilityNodeInfo> found=new ArrayList<>();
            for(AccessibilityNodeInfo n:nodes) if(norm(label(n)).equals(norm(target))) {
                AccessibilityNodeInfo candidate=clickable(n);
                if(candidate!=null && !found.contains(candidate)) found.add(candidate);
            }
            if(found.size()==1) return found.get(0);
        }
        return null;
    }
    private AccessibilityNodeInfo confirmation() { return button("确认退出","确定","确认","退出登录","退出"); }
    private boolean fill(AccessibilityNodeInfo n,String value) {
        if(n==null || !n.isEditable() || !n.isEnabled() || !Target.PACKAGE.equals(s(n.getPackageName()))) return false;
        Bundle args=new Bundle(); args.putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE,value);
        return n.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT,args);
    }
    public boolean perform(SwitchEngine.Action action,Account account,String password) {
        if(!Target.PACKAGE.equals(facts.packageName)) return false;
        AccessibilityNodeInfo n=null;
        switch(action) {
            case FILL_USERNAME: return facts.loginForm && fill(user,account.username);
            case FILL_PASSWORD: return facts.loginForm && facts.usernameMatches && fill(pass,password);
            case SCHOOL_QUERY: return facts.schoolPicker && fill(query,account.school);
            case OPEN_SCHOOL: n=clickable(school); break;
            case SELECT_SCHOOL: if(facts.schoolPicker) n=button(account.school); break;
            case MY: n=button("我的","我"); break;
            case SETTINGS: n=button("设置","系统设置"); break;
            case LOGOUT: n=button("退出登录","退出当前账号","切换账号"); break;
            case CONFIRM_LOGOUT: if(facts.logoutDialog) n=confirmation(); break;
            case PASSWORD_MODE: n=button("账号密码登录","密码登录","使用密码登录","账号登录"); break;
            case SUBMIT: if(facts.usernameMatches && facts.loginForm) n=button("登录","登 录"); break;
            default: return false;
        }
        return n!=null && n.performAction(AccessibilityNodeInfo.ACTION_CLICK);
    }
}
