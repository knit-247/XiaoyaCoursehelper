package cn.keli.xiaoya.accounts;

public final class SwitchEngineTest {
    private static int count;
    private static SwitchFacts facts() { SwitchFacts f=new SwitchFacts();f.packageName=Target.PACKAGE;return f; }
    private static SwitchFacts login() { SwitchFacts f=facts();f.loginForm=f.loginButton=f.schoolSelected=true;return f; }
    private static void check(boolean ok) { if(!ok)throw new AssertionError("unexpected switch action"); }
    private static void eq(SwitchEngine.Action a,SwitchEngine.Action b) { if(a!=b)throw new AssertionError("Expected "+a+" got "+b); }
    private static void ack(SwitchEngine e,SwitchEngine.Action a,long t) { e.acknowledge(a,true,t); }
    private static void test(String title,Runnable body) { body.run();count++;System.out.println("PASS "+title); }
    public static void main(String[] args) {
        test("no actions in other applications",()->{SwitchFacts f=login();f.packageName="other";eq(SwitchEngine.Action.WAIT,new SwitchEngine(0).next(f,1000));});
        test("unknown page requests manual navigation",()->eq(SwitchEngine.Action.MANUAL,new SwitchEngine(0).next(facts(),1000)));
        test("home identity and school both required for already logged in success",()->{SwitchFacts f=facts();f.home=f.identityMatches=true;SwitchEngine e=new SwitchEngine(0);eq(SwitchEngine.Action.MANUAL,e.next(f,1000));f.tenantMatches=true;eq(SwitchEngine.Action.DONE,e.next(f,2000));});
        test("my page can directly expose logout without settings",()->{SwitchFacts f=facts();SwitchEngine e=new SwitchEngine(0);f.myTab=true;eq(SwitchEngine.Action.MY,e.next(f,1000));ack(e,SwitchEngine.Action.MY,1000);f.logout=true;eq(SwitchEngine.Action.LOGOUT,e.next(f,2000));});
        test("logout confirmation requires a logout request",()->{SwitchFacts f=facts();f.logout=f.logoutDialog=true;eq(SwitchEngine.Action.MANUAL,new SwitchEngine(0).next(f,1000));});
        test("logout confirmation clicked only once",()->{SwitchEngine e=new SwitchEngine(0);SwitchFacts f=facts();ack(e,SwitchEngine.Action.LOGOUT,1000);f.logoutDialog=true;eq(SwitchEngine.Action.CONFIRM_LOGOUT,e.next(f,2000));ack(e,SwitchEngine.Action.CONFIRM_LOGOUT,2000);eq(SwitchEngine.Action.MANUAL,e.next(f,3000));});
        test("school must be selected before credentials",()->{SwitchFacts f=login();f.schoolSelected=false;f.schoolEntry=true;eq(SwitchEngine.Action.OPEN_SCHOOL,new SwitchEngine(0).next(f,1000));});
        test("school picker selects exact available school",()->{SwitchFacts f=facts();f.schoolPicker=f.schoolOption=true;eq(SwitchEngine.Action.SELECT_SCHOOL,new SwitchEngine(0).next(f,1000));});
        test("school query is entered only once",()->{SwitchFacts f=facts();f.schoolPicker=f.schoolSearch=true;SwitchEngine e=new SwitchEngine(0);eq(SwitchEngine.Action.SCHOOL_QUERY,e.next(f,1000));ack(e,SwitchEngine.Action.SCHOOL_QUERY,1000);eq(SwitchEngine.Action.MANUAL_SCHOOL,e.next(f,2000));});
        test("manual school confirmation cannot approve visible wrong school",()->{SwitchFacts f=login();f.schoolSelected=false;f.schoolMismatch=true;SwitchEngine e=new SwitchEngine(0);eq(SwitchEngine.Action.MANUAL_SCHOOL,e.next(f,1000));check(!e.confirmSchool(f,2000));});
        test("manual school confirmation requires current login page",()->{SwitchFacts f=login();f.schoolSelected=false;SwitchEngine e=new SwitchEngine(0);eq(SwitchEngine.Action.MANUAL_SCHOOL,e.next(f,1000));f.packageName="other";check(!e.confirmSchool(f,2000));});
        test("confirmed unrecognized school permits login continuation",()->{SwitchFacts f=login();f.schoolSelected=false;SwitchEngine e=new SwitchEngine(0);eq(SwitchEngine.Action.MANUAL_SCHOOL,e.next(f,1000));check(e.confirmSchool(f,2000));eq(SwitchEngine.Action.FILL_USERNAME,e.next(f,3000));});
        test("username rechecked before password",()->{SwitchEngine e=new SwitchEngine(0);SwitchFacts f=login();eq(SwitchEngine.Action.FILL_USERNAME,e.next(f,1000));ack(e,SwitchEngine.Action.FILL_USERNAME,1000);eq(SwitchEngine.Action.MANUAL,e.next(f,2000));f.usernameMatches=true;eq(SwitchEngine.Action.FILL_PASSWORD,e.next(f,3000));});
        test("login submits only once while response is unknown",()->{SwitchEngine e=new SwitchEngine(0);SwitchFacts f=login();f.usernameMatches=true;ack(e,SwitchEngine.Action.FILL_USERNAME,1000);ack(e,SwitchEngine.Action.FILL_PASSWORD,2000);eq(SwitchEngine.Action.SUBMIT,e.next(f,3000));ack(e,SwitchEngine.Action.SUBMIT,3000);for(int t=4000;t<100000;t+=1000)eq(SwitchEngine.Action.WAIT,e.next(f,t));});
        test("login error after submission ends request",()->{SwitchEngine e=new SwitchEngine(0);ack(e,SwitchEngine.Action.SUBMIT,1000);SwitchFacts f=login();f.loginError=true;eq(SwitchEngine.Action.FAILED,e.next(f,2000));});
        test("challenge prevents navigation and filling",()->{SwitchFacts f=login();f.challenge=true;eq(SwitchEngine.Action.CHALLENGE,new SwitchEngine(0).next(f,1000));});
        test("challenge after submission waits rather than resubmits",()->{SwitchEngine e=new SwitchEngine(0);ack(e,SwitchEngine.Action.SUBMIT,1000);SwitchFacts f=login();f.challenge=true;eq(SwitchEngine.Action.CHALLENGE,e.next(f,2000));});
        test("registration and reset pages never receive credentials",()->{SwitchFacts f=login();f.unsafeForm=true;eq(SwitchEngine.Action.MANUAL,new SwitchEngine(0).next(f,1000));});
        test("home after submission requires identity confirmation",()->{SwitchEngine e=new SwitchEngine(0);ack(e,SwitchEngine.Action.SUBMIT,1000);SwitchFacts f=facts();f.home=true;eq(SwitchEngine.Action.VERIFY_ACCOUNT,e.next(f,2000));check(e.confirmIdentity(f,3000));eq(SwitchEngine.Action.DONE,e.next(f,4000));});
        test("identity confirmation revoked when page changes",()->{SwitchEngine e=new SwitchEngine(0);ack(e,SwitchEngine.Action.SUBMIT,1000);SwitchFacts f=facts();f.home=true;e.next(f,2000);f.home=false;check(!e.confirmIdentity(f,3000));});
        test("exact school and identity complete automatically",()->{SwitchEngine e=new SwitchEngine(0);ack(e,SwitchEngine.Action.SUBMIT,1000);SwitchFacts f=facts();f.home=f.identityMatches=f.tenantMatches=true;eq(SwitchEngine.Action.DONE,e.next(f,2000));});
        test("manual login after filling never logs the user out again",()->{SwitchEngine e=new SwitchEngine(0);ack(e,SwitchEngine.Action.FILL_USERNAME,1000);ack(e,SwitchEngine.Action.FILL_PASSWORD,2000);SwitchFacts f=facts();f.home=f.logout=f.myTab=true;eq(SwitchEngine.Action.VERIFY_ACCOUNT,e.next(f,3000));});
        test("stop prevents later events from resuming",()->{SwitchEngine e=new SwitchEngine(0);e.cancel();eq(SwitchEngine.Action.CANCELLED,e.next(login(),1000));check(!e.confirmIdentity(login(),2000));});
        test("deadline applies outside target app",()->{SwitchFacts f=facts();f.packageName="other";eq(SwitchEngine.Action.TIMED_OUT,new SwitchEngine(0).next(f,180000));});
        test("failed action dispatch is never retried blindly",()->{SwitchEngine e=new SwitchEngine(0);e.acknowledge(SwitchEngine.Action.FILL_PASSWORD,false,1000);eq(SwitchEngine.Action.FAILED,e.next(login(),2000));});
        test("cooldown prevents fast duplicate navigation",()->{SwitchEngine e=new SwitchEngine(0);ack(e,SwitchEngine.Action.MY,1000);eq(SwitchEngine.Action.WAIT,e.next(login(),1100));});
        test("old account constructors keep empty school and new model keeps school",()->{check(new Account("id","n","u","cipher",0).school.isEmpty());check(new Account("id","n","u","cipher",0,0,"fixture school").school.equals("fixture school"));});
        System.out.println("SWITCH_ENGINE_TESTS_PASSED "+count);
    }
}
