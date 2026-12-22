package cn.keli.xiaoya.accounts;

public final class Account {
    public final String id, name, username, encryptedPassword, school;
    public final long lastConfirmed, lastFilled;
    public Account(String id, String name, String username, String encryptedPassword, long lastConfirmed) {
        this(id, name, username, encryptedPassword, lastConfirmed, 0);
    }
    public Account(String id, String name, String username, String encryptedPassword, long lastConfirmed, long lastFilled) {
        this(id, name, username, encryptedPassword, lastConfirmed, lastFilled, "");
    }
    public Account(String id, String name, String username, String encryptedPassword, long lastConfirmed, long lastFilled, String school) {
        this.id = id; this.name = name; this.username = username;
        this.encryptedPassword = encryptedPassword; this.lastConfirmed = lastConfirmed; this.lastFilled = lastFilled;
        this.school = school == null ? "" : school;
    }
    public boolean hasPassword() { return !encryptedPassword.isEmpty(); }
    public String maskedUsername() {
        if (username.length() < 5) return username;
        return username.substring(0, 2) + "••••" + username.substring(username.length() - 2);
    }
}
