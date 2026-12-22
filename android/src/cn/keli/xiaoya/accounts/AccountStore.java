package cn.keli.xiaoya.accounts;

import android.content.Context;
import android.content.SharedPreferences;
import org.json.JSONArray;
import org.json.JSONObject;
import java.util.ArrayList;
import java.util.List;
import java.util.UUID;

public final class AccountStore {
    private final SharedPreferences prefs;
    public AccountStore(Context context) { prefs = context.getSharedPreferences("accounts", Context.MODE_PRIVATE); }
    public List<Account> all() throws Exception {
        JSONArray rows = new JSONArray(prefs.getString("records", "[]"));
        List<Account> result = new ArrayList<>();
        for (int n = 0; n < rows.length(); n++) {
            JSONObject r = rows.getJSONObject(n);
            result.add(new Account(r.getString("id"), r.getString("name"), r.getString("username"),
                                  r.optString("password", ""), r.optLong("lastConfirmed", 0), r.optLong("lastFilled", 0), r.optString("school", "")));
        }
        return result;
    }
    public Account find(String id) throws Exception {
        for (Account account : all()) if (account.id.equals(id)) return account;
        throw new IllegalArgumentException("账号已移除");
    }
    private void write(List<Account> accounts) throws Exception {
        JSONArray rows = new JSONArray();
        for (Account a : accounts) rows.put(new JSONObject().put("id", a.id).put("name", a.name)
            .put("username", a.username).put("password", a.encryptedPassword).put("lastConfirmed", a.lastConfirmed).put("lastFilled", a.lastFilled).put("school", a.school));
        if (!prefs.edit().putString("records", rows.toString()).commit()) throw new IllegalStateException("保存失败");
    }
    public void save(Account previous, String name, String username, String newPassword, boolean forgetPassword) throws Exception {
        save(previous, name, username, newPassword, forgetPassword, previous == null ? "" : previous.school);
    }
    public void save(Account previous, String name, String username, String newPassword, boolean forgetPassword, String school) throws Exception {
        username = username.trim(); name = name.trim();
        school = school.trim();
        if (name.isEmpty() || username.isEmpty()) throw new IllegalArgumentException("请填写备注名称和登录账号");
        List<Account> accounts = all();
        String id = previous == null ? UUID.randomUUID().toString() : previous.id;
        for (Account a : accounts) if (!a.id.equals(id) && a.username.equals(username) && a.school.equals(school))
            throw new IllegalArgumentException("此学校的登录账号已添加，请编辑已有账号");
        boolean identityChanged = previous != null && (!previous.username.equals(username) || !previous.school.equals(school));
        boolean credentialsChanged = previous != null && (!previous.username.equals(username)
            || (!previous.school.isEmpty() && !previous.school.equals(school)));
        if (credentialsChanged && newPassword.isEmpty() && !forgetPassword && previous.hasPassword())
            throw new IllegalArgumentException("更改账号或已配置学校时请重新填写密码，或选择不保存密码");
        String password = forgetPassword ? "" : (!newPassword.isEmpty() ? new Vault().encrypt(id, newPassword)
            : previous == null ? "" : previous.encryptedPassword);
        Account updated = new Account(id, name, username, password,
            previous == null || identityChanged ? 0 : previous.lastConfirmed,
            previous == null || identityChanged ? 0 : previous.lastFilled, school);
        int index = -1;
        for (int n = 0; n < accounts.size(); n++) if (accounts.get(n).id.equals(id)) index = n;
        if (index < 0) accounts.add(updated); else accounts.set(index, updated);
        write(accounts);
    }
    public void delete(String id) throws Exception {
        List<Account> accounts = all();
        accounts.removeIf(a -> a.id.equals(id)); write(accounts);
        if (id.equals(preferredId())) prefs.edit().remove("preferredId").apply();
    }
    public String preferredId() { return prefs.getString("preferredId", ""); }
    public void prefer(String id) throws Exception {
        find(id);
        if (!prefs.edit().putString("preferredId", id).commit()) throw new IllegalStateException("保存失败");
    }
    public void filled(String id) throws Exception {
        List<Account> accounts = all();
        for (int n = 0; n < accounts.size(); n++) {
            Account a = accounts.get(n);
            if (a.id.equals(id)) accounts.set(n, new Account(a.id, a.name, a.username, a.encryptedPassword, a.lastConfirmed, System.currentTimeMillis(), a.school));
        }
        write(accounts);
    }
    public void confirmed(String id) throws Exception {
        List<Account> accounts = all();
        for (int n=0; n<accounts.size(); n++) {
            Account a=accounts.get(n);
            if (a.id.equals(id)) accounts.set(n, new Account(a.id, a.name, a.username, a.encryptedPassword,
                System.currentTimeMillis(), a.lastFilled, a.school));
        }
        write(accounts);
    }
}
