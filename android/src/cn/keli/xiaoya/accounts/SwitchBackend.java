package cn.keli.xiaoya.accounts;

import android.content.Context;

/** Future supported API handoff can replace the UI implementation without replacing account storage. */
public interface SwitchBackend {
    boolean connected();
    boolean active();
    void start(Context context, Account account) throws Exception;
    void stop();
    String status();
}
