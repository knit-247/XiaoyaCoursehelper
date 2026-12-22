package cn.keli.xiaoya.accounts;

/** Bounded state machine. One account per request; no repeated submission after ambiguous results. */
public final class SwitchEngine {
    public enum Action {
        WAIT, MY, SETTINGS, LOGOUT, CONFIRM_LOGOUT, PASSWORD_MODE,
        OPEN_SCHOOL, SCHOOL_QUERY, SELECT_SCHOOL, FILL_USERNAME, FILL_PASSWORD, SUBMIT,
        MANUAL, MANUAL_SCHOOL, CHALLENGE, VERIFY_ACCOUNT, DONE, FAILED, TIMED_OUT, CANCELLED
    }
    public static final long TIMEOUT_MS=180000;
    private final long started;
    private long readyAt;
    private int actions;
    private boolean my, settings, logout, logoutConfirmed, passwordMode, schoolOpened, schoolQueried, schoolChosen;
    private boolean username, password, submitted, cancelled, failed, done, manualSchool;
    private boolean awaitingSchool, awaitingIdentity;
    public SwitchEngine(long now) { started=now; }
    public Action next(SwitchFacts f, long now) {
        awaitingSchool=false; awaitingIdentity=false;
        if(cancelled) return Action.CANCELLED;
        if(done) return Action.DONE;
        if(failed) return Action.FAILED;
        if(now-started>=TIMEOUT_MS || actions>=20) return Action.TIMED_OUT;
        if(!Target.PACKAGE.equals(f.packageName) || now<readyAt) return Action.WAIT;
        if(f.challenge) return Action.CHALLENGE;
        if(submitted) {
            if(f.loginError) { failed=true; return Action.FAILED; }
            if(f.home && !f.loginForm) return verify(f);
            return Action.WAIT;
        }
        if(username && password && f.home && !f.loginForm) return verify(f);
        if(!logout && f.home && f.identityMatches && f.tenantMatches) { done=true; return Action.DONE; }
        if(f.unsafeForm) return Action.MANUAL;
        if(f.schoolPicker) {
            if(f.schoolOption && !schoolChosen) return Action.SELECT_SCHOOL;
            if(f.schoolSearch && !schoolQueried) return Action.SCHOOL_QUERY;
            awaitingSchool=true; return Action.MANUAL_SCHOOL;
        }
        if(f.loginForm) {
            if(!f.schoolSelected && (!manualSchool || f.schoolMismatch)) {
                if(f.schoolEntry && !schoolOpened) return Action.OPEN_SCHOOL;
                awaitingSchool=true; return Action.MANUAL_SCHOOL;
            }
            if(!username) return Action.FILL_USERNAME;
            if(!f.usernameMatches) return Action.MANUAL;
            if(!password) return Action.FILL_PASSWORD;
            return f.loginButton ? Action.SUBMIT : Action.MANUAL;
        }
        if(logout && f.logoutDialog && !logoutConfirmed) return Action.CONFIRM_LOGOUT;
        if(!logout && f.logout && !f.logoutDialog) return Action.LOGOUT;
        if(f.passwordMode && !passwordMode) return Action.PASSWORD_MODE;
        if(f.settings && !settings && !logout) return Action.SETTINGS;
        if(f.myTab && !my && !settings && !logout) return Action.MY;
        return Action.MANUAL;
    }
    private Action verify(SwitchFacts f) {
        if(f.identityMatches && f.tenantMatches) { done=true; return Action.DONE; }
        awaitingIdentity=true; return Action.VERIFY_ACCOUNT;
    }
    public void acknowledge(Action action, boolean success, long now) {
        if(!success) { failed=true; return; }
        actions++; readyAt=now+800;
        switch(action) {
            case MY: my=true; break;
            case SETTINGS: settings=true; break;
            case LOGOUT: logout=true; break;
            case CONFIRM_LOGOUT: logoutConfirmed=true; break;
            case PASSWORD_MODE: passwordMode=true; break;
            case OPEN_SCHOOL: schoolOpened=true; break;
            case SCHOOL_QUERY: schoolQueried=true; break;
            case SELECT_SCHOOL: schoolChosen=true; username=false; password=false; manualSchool=false; break;
            case FILL_USERNAME: username=true; break;
            case FILL_PASSWORD: password=true; break;
            case SUBMIT: submitted=true; break;
            default: failed=true;
        }
    }
    public boolean confirmSchool(SwitchFacts f,long now) {
        if(next(f,now)!=Action.MANUAL_SCHOOL || !f.loginForm || f.challenge || f.schoolMismatch) return false;
        manualSchool=true; return true;
    }
    public boolean confirmIdentity(SwitchFacts f,long now) {
        if(next(f,now)!=Action.VERIFY_ACCOUNT) return false;
        done=true; return true;
    }
    public boolean awaitingSchool() { return awaitingSchool; }
    public boolean awaitingIdentity() { return awaitingIdentity; }
    public boolean submitted() { return submitted; }
    public void cancel() { cancelled=true; }
}
