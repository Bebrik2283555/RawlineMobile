"""Port VK Teams TURN auth (creds_teams.go, creds_teams_store.go, creds_teams_test.go) into Rawline's qwdtt bridge."""
from pathlib import Path
import shutil
import sys

DEFAULT_TEAMS_SRC = Path(r"C:\3x-ui fork\qwdtt\proxy-turn-vk-android-master(latest)\go_client")

root = Path(sys.argv[1]).resolve()
teams_src = Path(sys.argv[2]).resolve() if len(sys.argv) > 2 else DEFAULT_TEAMS_SRC
if not teams_src.is_dir():
    raise SystemExit(f"VK Teams Go source directory not found: {teams_src}")

for name in ("creds_teams.go", "creds_teams_store.go", "creds_teams_test.go"):
    shutil.copyfile(teams_src / name, root / name)

# 1. vk_account.go: accept vkAuthModeTeams ("teams") in setVkAuthMode.
p = root / "vk_account.go"
s = p.read_text(encoding="utf-8")
old_mode = '''func setVkAuthMode(mode string) string {
\tmode = strings.ToLower(strings.TrimSpace(mode))
\tif mode != "anonymous" {
\t\tmode = "account"
\t}'''
new_mode = '''func setVkAuthMode(mode string) string {
\tmode = strings.ToLower(strings.TrimSpace(mode))
\tif mode != "anonymous" && mode != vkAuthModeTeams {
\t\tmode = "account"
\t}'''
if new_mode not in s:
    assert s.count(old_mode) == 1, "vk_account.go setVkAuthMode changed"
    s = s.replace(old_mode, new_mode, 1)
    p.write_text(s, encoding="utf-8", newline="\n")

# 2. creds.go: route getVkCredsCached and StreamCredentialsCache.invalidate to VK Teams when active.
p = root / "creds.go"
s = p.read_text(encoding="utf-8")
old_inv = "\tc.mutex.Lock()\n\tc.creds = TurnCredentials{}\n\tc.mutex.Unlock()\n\n\tc.errorCount.Store(0)"
new_inv = """\tc.mutex.Lock()
\tc.creds = TurnCredentials{}
\tc.mutex.Unlock()

\tif getVkAuthMode() == vkAuthModeTeams {
\t\tdropTeamsStored(getCacheID(streamID))
\t}

\tc.errorCount.Store(0)"""
if "dropTeamsStored(" not in s:
    assert s.count(old_inv) == 1, "creds.go invalidate() changed"
    s = s.replace(old_inv, new_inv, 1)

old_get = """func getVkCredsCached(ctx context.Context, link string, streamID int) (string, string, []string, error) {
\treturn getStreamCache(streamID).getOrRefresh(ctx, link, streamID, fetchCachedVKCredentials)
}"""
new_get = """func getVkCredsCached(ctx context.Context, link string, streamID int) (string, string, []string, error) {
\tsource := fetchCachedVKCredentials
\tif getVkAuthMode() == vkAuthModeTeams {
\t\tsource = fetchTeamsCredentials
\t}
\treturn getStreamCache(streamID).getOrRefresh(ctx, link, streamID, source)
}"""
if "fetchTeamsCredentials" not in s:
    assert s.count(old_get) == 1, "creds.go getVkCredsCached() changed"
    s = s.replace(old_get, new_get, 1)
p.write_text(s, encoding="utf-8", newline="\n")

# 3. main.go: add -teams-cache flag, placeholder link for teams, and 9..54 worker cap for teams.
p = root / "main.go"
s = p.read_text(encoding="utf-8")
if '"-teams-cache"' not in s and '"teams-cache"' not in s:
    marker = '\tobfsMode := flag.String("obfs",'
    assert s.count(marker) == 1, "main.go flag block changed"
    s = s.replace(marker, '\tteamsCache := flag.String("teams-cache", "", "файл кэша кредов VK Teams (только -vk-auth teams)")\n' + marker, 1)
if "setTeamsCacheFile(*teamsCache)" not in s:
    marker = "\thashes := ParseHashes(*vkHash)"
    assert s.count(marker) == 1, "main.go ParseHashes block changed"
    s = s.replace(marker, marker + """
\tif activeVkAuthMode == vkAuthModeTeams {
\t\tsetTeamsCacheFile(*teamsCache)
\t\t*vkHash = teamsLinkPlaceholder
\t\thashes = []string{teamsLinkPlaceholder}
\t}""", 1)
if "teamsMaxWorkers" not in s:
    cap_marker = "\tmaxWorkers := 162"
    if cap_marker in s:
        s = s.replace(cap_marker, """\tconst teamsMaxWorkers = 54
\tmaxWorkers := 162
\tif getVkAuthMode() == vkAuthModeTeams {
\t\tmaxWorkers = teamsMaxWorkers
\t}""", 1)
p.write_text(s, encoding="utf-8", newline="\n")

# 4. bridge_config.go: accept teams_cache, allow empty hashes in teams mode, forward -teams-cache.
p = root / "bridge_config.go"
s = p.read_text(encoding="utf-8")
if 'TeamsCache string `json:"teams_cache"`' not in s:
    marker = 'VKAuth string `json:"vk_auth"`'
    assert s.count(marker) == 1, "bridge_config.go VKAuth field missing (run prepare_qwdtt145.py first)"
    s = s.replace(marker, marker + '\n\tTeamsCache string `json:"teams_cache"`', 1)
    # Allow empty hashes in teams mode.
    old_hashes = "len(c.Hashes) == 0"
    if old_hashes in s:
        s = s.replace(old_hashes, '(len(c.Hashes) == 0 && c.VKAuth != "teams")', 1)
    # Cap workers to 54 in teams mode when clamping in bridge_config.
    old_vk_flag = '"-vk-auth": c.VKAuth,'
    if old_vk_flag in s and '"-teams-cache"' not in s:
        s = s.replace(old_vk_flag, old_vk_flag + ' "-teams-cache": c.TeamsCache,', 1)
p.write_text(s, encoding="utf-8", newline="\n")

# 5. csqtt_bridge.go: allow empty hashes and teams_cache in teams mode.
p = root / "csqtt_bridge.go"
s = p.read_text(encoding="utf-8")
if 'TeamsCache string `json:"teams_cache"`' not in s:
    marker = 'VKAnonPath string'
    # Add TeamsCache / VKAuth if not present on csqttConfig
    if 'VKAuth string `json:"vk_auth"`' not in s:
        for candidate in ('\tVKAnonPath string `json:"vk_anon_path"`', '\tVKAnonPath string'):
            if candidate in s:
                s = s.replace(candidate, candidate + '\n\tVKAuth string `json:"vk_auth"`\n\tTeamsCache string `json:"teams_cache"`', 1)
                break
    else:
        s = s.replace('VKAuth string `json:"vk_auth"`', 'VKAuth string `json:"vk_auth"`\n\tTeamsCache string `json:"teams_cache"`', 1)
    if "len(c.Hashes) == 0" in s:
        s = s.replace("len(c.Hashes) == 0", '(len(c.Hashes) == 0 && c.VKAuth != "teams")', 1)
p.write_text(s, encoding="utf-8", newline="\n")

(root / "rawline_vk_teams_test.go").write_text('''package main

import (
\t"os"
\t"testing"
)

func TestBridgeConfigAndCSQTTAcceptTeamsWithoutHashes(t *testing.T) {
\tdir := t.TempDir()
\tqpath := dir + "/qwdtt-teams.json"
\tcpath := dir + "/csqtt-teams.json"
\tcache := dir + "/teams_creds.json"
\tqcfg := `{"peer":"192.0.2.1:56000","listen":"127.0.0.1:9000","socks":"127.0.0.1:1080","socks_user":"u","socks_pass":"p","password":"secret","device_id":"dev1","hashes":[],"mode":"wg","workers":18,"obfs":"audio","vk_anon_path":"vkcalls","captcha_mode":"auto","vk_auth":"teams","teams_cache":"` + cache + `"}`
\tccfg := `{"peer":"192.0.2.1:46000","listen":"127.0.0.1:9000","socks":"127.0.0.1:1080","socks_user":"u","socks_pass":"p","password":"secret","device_id":"dev1","hashes":[],"workers":18,"obfs":"unified","vk_anon_path":"vkcalls","captcha_mode":"auto","vk_auth":"teams","teams_cache":"` + cache + `"}`
\tif err := os.WriteFile(qpath, []byte(qcfg), 0600); err != nil {
\t\tt.Fatal(err)
\t}
\tcfg, err := readBridgeConfig(qpath)
\tif err != nil || cfg.VKAuth != "teams" || cfg.TeamsCache != cache {
\t\tt.Fatalf("readBridgeConfig teams: %+v %v", cfg, err)
\t}
\tif err := os.WriteFile(cpath, []byte(ccfg), 0600); err != nil {
\t\tt.Fatal(err)
\t}
\tcsqttCfg, err := readCSQTTConfig(cpath)
\tif err != nil || csqttCfg.VKAuth != "teams" {
\t\tt.Fatalf("readCSQTTConfig teams: %+v %v", csqttCfg, err)
\t}
}
''', encoding="utf-8", newline="\n")
