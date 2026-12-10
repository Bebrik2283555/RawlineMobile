"""Port full qWDTT 1.5.1 into Rawline's Android/mobile qwdtt bridge.

Run after prepare_qwdtt145.py, prepare_android_qwdtt.py, and prepare_csqtt_compat_bridge.py.
Keeps Rawline's mobile bridge files (bridge_config.go, csqtt_bridge.go, turn_account*.go,
raw_netstack.go, group_credentials.go, ping_probe.go, dispatcher.go, tun_fd*.go,
turn_endpoint.go, socks5.go, socks_wg.go, doh.go, go.mod/go.sum) and teardown/captcha hooks
while bringing over full qWDTT 1.5.1 (obfs/rtp_streams unified dual-stream, creds_teams*,
vk_anon_disabled, account worker plan, netdiag, session/group/creds/main updates).
"""
from pathlib import Path
import re
import shutil
import sys

DEFAULT_151_SRC = Path(r"C:\3x-ui fork\qwdtt\proxy-turn-vk-android-master(latest)\go_client")

root = Path(sys.argv[1]).resolve()
src151 = Path(sys.argv[2]).resolve() if len(sys.argv) > 2 else DEFAULT_151_SRC
if not src151.is_dir():
    raise SystemExit(f"qWDTT 1.5.1 go_client directory not found: {src151}")


def replace_once(text: str, old: str, new: str, label: str) -> str:
    n = text.count(old)
    if n != 1:
        raise SystemExit(f"{label}: expected 1 match, got {n}")
    return text.replace(old, new, 1)


def copy_norm(src_name: str, dst_name: str | None = None) -> None:
    content = (src151 / src_name).read_text(encoding="utf-8").replace("\r\n", "\n")
    (root / (dst_name or src_name)).write_text(content, encoding="utf-8", newline="\n")


# 1. Copy new 1.5.1 files and clean upstream upgrades (no Rawline-specific edits).
for name in (
    "account_workers_test.go",
    "creds_cache_test.go",
    "creds_teams.go",
    "creds_teams_store.go",
    "creds_teams_test.go",
    "obfs_test.go",
    "rtp_streams.go",
    "vk_anon_disabled.go",
    "vk_anon_disabled_test.go",
    "obfs.go",
    "netdiag.go",
    "captcha_v2.go",
    "captcha_v2_slider.go",
    "creds_vkcalls.go",
    "profiles.go",
):
    copy_norm(name)

# Keep Android SO_REUSEADDR listen.go from 1.5.1 while staying buildable on GOOS=windows for unit tests.
listen_src = (src151 / "listen.go").read_text(encoding="utf-8").replace("\r\n", "\n")
if not listen_src.startswith("//go:build"):
    listen_src = "//go:build !windows\n\n" + listen_src
(root / "listen.go").write_text(listen_src, encoding="utf-8", newline="\n")
(root / "listen_windows.go").write_text(
    '//go:build windows\n\npackage main\n\nimport "net"\n\nfunc listenUDP(address string) (net.PacketConn, error) { return net.ListenPacket("udp", address) }\n',
    encoding="utf-8",
    newline="\n",
)

# 2. vk_account.go: accept vkAuthModeTeams ("teams") in setVkAuthMode while keeping activeTurnAccount/RawlineAccountAuthMu.
p = root / "vk_account.go"
s = p.read_text(encoding="utf-8").replace("\r\n", "\n")
s = replace_once(
    s,
    '''func setVkAuthMode(mode string) string {
\tmode = strings.ToLower(strings.TrimSpace(mode))
\tif mode != "anonymous" {
\t\tmode = "account"
\t}''',
    '''func setVkAuthMode(mode string) string {
\tmode = strings.ToLower(strings.TrimSpace(mode))
\tif mode != "anonymous" && mode != vkAuthModeTeams {
\t\tmode = "account"
\t}''',
    "vk_account.go setVkAuthMode",
)
p.write_text(s, encoding="utf-8", newline="\n")

# 3. creds.go: keep Rawline's requestWebViewCaptcha + DNS helpers, add 1.5.1 VK Teams + vk_anon_disabled hooks.
p = root / "creds.go"
s = p.read_text(encoding="utf-8").replace("\r\n", "\n")
s = replace_once(
    s,
    "\tc.mutex.Lock()\n\tc.creds = TurnCredentials{}\n\tc.mutex.Unlock()\n\n\tc.errorCount.Store(0)",
    """\tc.mutex.Lock()
\tc.creds = TurnCredentials{}
\tc.mutex.Unlock()

\tif getVkAuthMode() == vkAuthModeTeams {
\t\tdropTeamsStored(getCacheID(streamID))
\t}

\tc.errorCount.Store(0)""",
    "creds.go invalidate",
)
old_get_cached = """func getVkCredsCached(ctx context.Context, link string, streamID int) (string, string, []string, error) {
\tcache := getStreamCache(streamID)
\tcacheID := getCacheID(streamID)

\tcache.mutex.RLock()
\tif cache.creds.Link == link && time.Now().Before(cache.creds.ExpiresAt) && len(cache.creds.ServerAddrs) > 0 {
\t\texpires := time.Until(cache.creds.ExpiresAt)
\t\tu, p := cache.creds.Username, cache.creds.Password
\t\taddr := cache.creds.ServerAddrs[streamID%len(cache.creds.ServerAddrs)]
\t\taddrs := cloneStringSlice(cache.creds.ServerAddrs)
\t\tcache.mutex.RUnlock()
\t\tlog.Printf("[STREAM %d] [VK Auth] Using cached credentials (cache=%d, expires in %v, selected=%s, urls=%d)", streamID, cacheID, expires.Truncate(time.Second), addr, len(addrs))
\t\treturn u, p, addrs, nil
\t}
\tcache.mutex.RUnlock()

\tcache.mutex.Lock()
\tdefer cache.mutex.Unlock()

\t// Double-check inside lock
\tif cache.creds.Link == link && time.Now().Before(cache.creds.ExpiresAt) && len(cache.creds.ServerAddrs) > 0 {
\t\treturn cache.creds.Username, cache.creds.Password, cloneStringSlice(cache.creds.ServerAddrs), nil
\t}

\tuser, pass, addrs, err := fetchVkCredsSerialized(ctx, link, streamID)
\tif err != nil {
\t\treturn "", "", nil, err
\t}

\tcache.creds = TurnCredentials{
\t\tUsername:    user,
\t\tPassword:    pass,
\t\tServerAddrs: addrs,
\t\tExpiresAt:   time.Now().Add(credentialLifetime - cacheSafetyMargin),
\t\tLink:        link,
\t}
\treturn user, pass, cloneStringSlice(addrs), nil
}"""
new_get_cached = """func getVkCredsCached(ctx context.Context, link string, streamID int) (string, string, []string, error) {
\tsource := fetchCachedVKCredentials
\tif getVkAuthMode() == vkAuthModeTeams {
\t\tsource = fetchTeamsCredentials
\t}
\treturn getStreamCache(streamID).getOrRefresh(ctx, link, streamID, source)
}

type credentialSource func(context.Context, string, int) (TurnCredentials, error)

func (cache *StreamCredentialsCache) getOrRefresh(ctx context.Context, link string, streamID int, fetch credentialSource) (string, string, []string, error) {
\tcacheID := getCacheID(streamID)
\tcache.mutex.RLock()
\tif cache.creds.Link == link && time.Now().Before(cache.creds.ExpiresAt) && len(cache.creds.ServerAddrs) > 0 {
\t\texpires := time.Until(cache.creds.ExpiresAt)
\t\tu, p := cache.creds.Username, cache.creds.Password
\t\taddr := cache.creds.ServerAddrs[streamID%len(cache.creds.ServerAddrs)]
\t\taddrs := cloneStringSlice(cache.creds.ServerAddrs)
\t\tcache.mutex.RUnlock()
\t\tlog.Printf("[STREAM %d] [VK Auth] Using cached credentials (cache=%d, expires in %v, selected=%s, urls=%d)", streamID, cacheID, expires.Truncate(time.Second), addr, len(addrs))
\t\treturn u, p, addrs, nil
\t}
\tcache.mutex.RUnlock()

\tcache.mutex.Lock()
\tdefer cache.mutex.Unlock()

\t// Double-check inside lock
\tif cache.creds.Link == link && time.Now().Before(cache.creds.ExpiresAt) && len(cache.creds.ServerAddrs) > 0 {
\t\treturn cache.creds.Username, cache.creds.Password, cloneStringSlice(cache.creds.ServerAddrs), nil
\t}

\tif err := ctx.Err(); err != nil {
\t\treturn "", "", nil, err
\t}
\tfresh, err := fetch(ctx, link, streamID)
\tif err != nil {
\t\treturn "", "", nil, err
\t}
\tif !time.Now().Before(fresh.ExpiresAt) || len(fresh.ServerAddrs) == 0 || fresh.Username == "" || fresh.Password == "" {
\t\treturn "", "", nil, fmt.Errorf("TURN source returned expired or incomplete credentials")
\t}
\tfresh.Link = link
\tcache.creds = fresh
\treturn fresh.Username, fresh.Password, cloneStringSlice(fresh.ServerAddrs), nil
}

func fetchCachedVKCredentials(ctx context.Context, link string, streamID int) (TurnCredentials, error) {
\tuser, pass, addrs, err := fetchVkCredsSerialized(ctx, link, streamID)
\tif err != nil {
\t\tif getVkAuthMode() != "account" && isVkAnonDisabledError(err) {
\t\t\tannounceVkAnonDisabled()
\t\t}
\t\treturn TurnCredentials{}, err
\t}

\treturn TurnCredentials{
\t\tUsername:    user,
\t\tPassword:    pass,
\t\tServerAddrs: addrs,
\t\tExpiresAt:   time.Now().Add(credentialLifetime - cacheSafetyMargin),
\t}, nil
}"""
s = replace_once(s, old_get_cached, new_get_cached, "creds.go getVkCredsCached")
s = replace_once(
    s,
    """\t\t\tif callErr, ok := asCallUnavailableError(err); ok {
\t\t\t\tlog.Printf("[STREAM %d] [VK Auth] VK Calls path returned non-retryable call error: %v", streamID, callErr)
\t\t\t\treturn "", "", nil, callErr
\t\t\t}""",
    """\t\t\tif callErr, ok := asCallUnavailableError(err); ok {
\t\t\t\tlog.Printf("[STREAM %d] [VK Auth] VK Calls path returned non-retryable call error: %v", streamID, callErr)
\t\t\t\treturn "", "", nil, callErr
\t\t\t}
\t\t\tif isVkAnonDisabledError(err) {
\t\t\t\tlog.Printf("[STREAM %d] [VK Auth] VK Calls: anonymous disabled (%s)", streamID, describeVKCallsFailure(err))
\t\t\t\treturn "", "", nil, err
\t\t\t}""",
    "creds.go getVkCreds vk_anon_disabled",
)
p.write_text(s, encoding="utf-8", newline="\n")

# 4. session.go: take 1.5.1 session.go (RFC 5285 / Dual / confirmTeamsStored) + Rawline stopAllocate/stopSessionIO/stopPingIO.
sess = (src151 / "session.go").read_text(encoding="utf-8").replace("\r\n", "\n")
sess = replace_once(
    sess,
    "\t\treturn false, fmt.Errorf(\"TURN клиент: %w\", err)\n\t}\n\tdefer tc.Close()\n\n\tif err = tc.Listen(); err != nil {",
    """\t\treturn false, fmt.Errorf("TURN клиент: %w", err)
\t}
\tdefer tc.Close()
\tstopAllocate := context.AfterFunc(ctx, func() { tc.Close(); _ = turnConnCloser.Close() })
\tdefer stopAllocate()

\tif err = tc.Listen(); err != nil {""",
    "session.go stopAllocate bind",
)
sess = replace_once(
    sess,
    "\tdefer relay.Close()\n\n\t// Reset error count on successful allocation",
    """\tdefer relay.Close()
\tif !stopAllocate() {
\t\treturn false, ctx.Err()
\t}

\t// Reset error count on successful allocation""",
    "session.go stopAllocate check",
)
sess = replace_once(
    sess,
    "\tdefer activeConn.Close()\n\n\tstats.ActiveConnections.Add(1)",
    """\tdefer activeConn.Close()
\t// Install teardown before GETCONF: its response can take 45 seconds.
\tdefer stopSessionIO(sessCtx, ctx, activeConn, tp.RawMode, deviceID)()
\tif err := ctx.Err(); err != nil {
\t\treturn false, err
\t}

\tstats.ActiveConnections.Add(1)""",
    "session.go stopSessionIO call",
)
sess = replace_once(
    sess,
    """\tstopConn := context.AfterFunc(sessCtx, func() {
\t\t_ = activeConn.SetDeadline(time.Now())
\t})
\tdefer stopConn()

\tif tp.RawMode {
\t\t// Транспорт — UDP через TURN, у сервера нет способа узнать о разрыве
\t\t// соединения кроме таймаута (см. handleConnRaw). Явно сообщаем о
\t\t// намеренном отключении, чтобы сервер сразу освободил слот в
\t\t// rawRouter вместо того чтобы ждать простоя — иначе "мёртвые"
\t\t// соединения от прошлого сеанса засоряют round-robin в downlinkLoop
\t\t// при быстром переподключении того же устройства.
\t\tgo func() {
\t\t\tselect {
\t\t\tcase <-ctx.Done():
\t\t\t\t_ = activeConn.SetWriteDeadline(time.Now().Add(500 * time.Millisecond))
\t\t\t\t_, _ = activeConn.Write([]byte("DISCONNECT_RAW:" + deviceID))
\t\t\tcase <-sessCtx.Done():
\t\t\t}
\t\t}()
\t}""",
    "",
    "session.go remove inline stopConn",
)
sess = replace_once(
    sess,
    "\tdefer turnConnCloser.Close()\n\n\tvar addrFamily turn.RequestedAddressFamily",
    """\tdefer turnConnCloser.Close()
\tstopPingIO := context.AfterFunc(ctx, func() { _ = turnConnCloser.Close() })
\tdefer stopPingIO()

\tvar addrFamily turn.RequestedAddressFamily""",
    "session.go stopPingIO",
)
sess += """
// stopSessionIO serializes DISCONNECT_RAW before relay cleanup.
func stopSessionIO(sessCtx, ctx context.Context, activeConn net.Conn, raw bool, deviceID string) func() {
\tshutdownDone := make(chan struct{})
\tstopConn := context.AfterFunc(sessCtx, func() {
\t\tdefer close(shutdownDone)
\t\tif raw && ctx.Err() != nil {
\t\t\t_ = activeConn.SetWriteDeadline(time.Now().Add(500 * time.Millisecond))
\t\t\t_, _ = activeConn.Write([]byte("DISCONNECT_RAW:" + deviceID))
\t\t}
\t\t_ = activeConn.SetDeadline(time.Now())
\t\t// A concurrent GETCONF can replace its read deadline after cancellation.
\t\t// Close after DISCONNECT so cancellation cannot be undone by that update.
\t\t_ = activeConn.Close()
\t})
\treturn func() {
\t\tif !stopConn() {
\t\t\t<-shutdownDone
\t\t}
\t}
}
"""
(root / "session.go").write_text(sess, encoding="utf-8", newline="\n")

# 5. group.go: take 1.5.1 group.go (accountWorkerPlan) + Rawline signalOnce/fetchGroupCredentials/desktopBridgeMode.
grp = (src151 / "group.go").read_text(encoding="utf-8").replace("\r\n", "\n")
grp = replace_once(
    grp,
    "\tvar configSent int32",
    """\t// A failed group must not leave every subsequent group waiting forever.
\tvar signalOnce sync.Once
\tsignalNext := func() {
\t\tif signalReady != nil {
\t\t\tsignalOnce.Do(func() { close(signalReady) })
\t\t}
\t}
\tdefer signalNext()

\tvar configSent int32""",
    "group.go signalOnce",
)
grp = replace_once(
    grp,
    """\tcredStreamID := groupID * 100
\tuser, pass, turnURLs, err := GetCreds(ctx, hash, credStreamID)
\tvar creds *Credentials
\tif err == nil {
\t\tcreds = &Credentials{User: user, Pass: pass, TurnURLs: turnURLs, CacheStreamID: credStreamID}
\t} else {
\t\tlog.Printf("[ГРУППА #%d] Ошибка кредов: %v", groupID, err)
\t\tmarkDiagCredsFailed()
\t\treturn
\t}""",
    """\tcredStreamID := groupID * 100
\tuser, pass, turnURLs, selectedHash, err := fetchGroupCredentials(ctx, tp.Hashes, hashIndex, credStreamID, getConfig, GetCreds)
\thash = selectedHash
\tvar creds *Credentials
\tif err == nil {
\t\tcreds = &Credentials{User: user, Pass: pass, TurnURLs: turnURLs, CacheStreamID: credStreamID}
\t} else {
\t\tlog.Printf("[ГРУППА #%d] Ошибка кредов: %v", groupID, err)
\t\tif getConfig && desktopBridgeMode && bridgeCancel != nil {
\t\t\tbridgeCancel()
\t\t}
\t\tmarkDiagCredsFailed()
\t\treturn
\t}""",
    "group.go fetchGroupCredentials",
)
grp = replace_once(
    grp,
    """\t\tgo func() {
\t\t\tdelayMs := 500 + rand.Intn(250)
\t\t\ttime.Sleep(time.Duration(delayMs) * time.Millisecond)
\t\t\tclose(signalReady)
\t\t\tlog.Printf("[ГРУППА #%d] Запущена, стартует следующая", groupID)
\t\t}()""",
    """\t\tgo func() {
\t\t\tdelayMs := 500 + rand.Intn(250)
\t\t\tselect {
\t\t\tcase <-time.After(time.Duration(delayMs) * time.Millisecond):
\t\t\tcase <-ctx.Done():
\t\t\t\treturn
\t\t\t}
\t\t\tsignalNext()
\t\t\tlog.Printf("[ГРУППА #%d] Запущена, стартует следующая", groupID)
\t\t}()""",
    "group.go signalNext",
)
(root / "group.go").write_text(grp, encoding="utf-8", newline="\n")

# 6. main.go: add -account-per-hash, -teams-cache, unified obfs, vk_anon_disabled hash-check,
#    teams 54-worker cap, accountWorkerPlan (preserving activeTurnAccount), enableTeamsUseTracking().
p = root / "main.go"
s = p.read_text(encoding="utf-8").replace("\r\n", "\n")
s = replace_once(
    s,
    '\tcase strings.Contains(text, "captcha_required")',
    '\tcase isVkAnonDisabledError(err):\n\t\treturn "auth", "VK отключил анонимный вход: нужен вход через аккаунт VK"\n\tcase strings.Contains(text, "captcha_required")',
    "main.go classifyHashCheckError",
)
s = replace_once(
    s,
    '\tnumW := flag.Int("n", 9, "количество воркеров")',
    '\tnumW := flag.Int("n", 9, "количество воркеров")\n\taccountPerHash := flag.Int("account-per-hash", accountDefaultWorkersPerHash, "потоков на одну ссылку в режиме аккаунта VK (1-10; квота VK — 10)")',
    "main.go accountPerHash flag",
)
s = replace_once(
    s,
    '\tvkAuthMode := flag.String("vk-auth", "anonymous", "режим VK авторизации (account/anonymous)")',
    '\tvkAuthMode := flag.String("vk-auth", "anonymous", "режим VK авторизации (account/anonymous/teams — VK Teams без ссылки на звонок)")',
    "main.go vk-auth desc",
)
s = replace_once(
    s,
    '\tobfsMode := flag.String("obfs", "audio", "режим обфускации (audio/video)")',
    '\tteamsCache := flag.String("teams-cache", "", "файл кэша кредов VK Teams (только -vk-auth teams)")\n\tobfsMode := flag.String("obfs", "audio", "режим обфускации (audio/video/unified)")',
    "main.go teams-cache & obfs flags",
)
s = replace_once(
    s,
    "\thashes := ParseHashes(*vkHash)\n",
    """\thashes := ParseHashes(*vkHash)
\tif activeVkAuthMode == vkAuthModeTeams {
\t\tsetTeamsCacheFile(*teamsCache)
\t\t*vkHash = teamsLinkPlaceholder
\t\thashes = []string{teamsLinkPlaceholder}
\t}
""",
    "main.go teams hashes placeholder",
)
old_workers_block = """\tmaxWorkers := 162
\tif *numW > maxWorkers {
\t\t*numW = maxWorkers
\t}
\tif activeTurnAccount != nil {
\t\t*numW = min(*numW, len(hashes)*workersPerGroup)
\t} else if getVkAuthMode() == "account" {
\t\tconst accountMaxWorkers = 4
\t\tif *numW > accountMaxWorkers {
\t\t\tlog.Printf("[КЛИЕНТ] Аккаунт VK: TURN-квота ~%d relay на сессию, потоков %d -> %d", accountMaxWorkers, *numW, accountMaxWorkers)
\t\t\t*numW = accountMaxWorkers
\t\t}
\t\tif *numW < 1 {
\t\t\t*numW = 1
\t\t}
\t} else {
\t\tif *numW < workersPerGroup {
\t\t\t*numW = workersPerGroup
\t\t}
\t\t*numW = (*numW / workersPerGroup) * workersPerGroup
\t}"""
new_workers_block = """\tconst teamsMaxWorkers = 54
\tmaxWorkers := 162
\tif getVkAuthMode() == vkAuthModeTeams {
\t\tmaxWorkers = teamsMaxWorkers
\t}
\tif *numW > maxWorkers {
\t\t*numW = maxWorkers
\t}
\tgroupSize := workersPerGroup
\tif activeTurnAccount != nil {
\t\t*numW = min(*numW, len(hashes)*workersPerGroup)
\t} else if getVkAuthMode() == "account" {
\t\trequested := *numW
\t\t*numW, groupSize = accountWorkerPlan(requested, *accountPerHash, len(hashes))
\t\tlog.Printf("[КЛИЕНТ] Аккаунт VK: %d потоков на ссылку × %d ссылок (запрошено %d, запускаю %d)", groupSize, len(hashes), requested, *numW)
\t} else {
\t\tif *numW < workersPerGroup {
\t\t\t*numW = workersPerGroup
\t\t}
\t\t*numW = (*numW / workersPerGroup) * workersPerGroup
\t}"""
s = replace_once(s, old_workers_block, new_workers_block, "main.go worker sizing")
s = replace_once(
    s,
    "\tnumGroups := (*numW + workersPerGroup - 1) / workersPerGroup",
    "\tnumGroups := (*numW + groupSize - 1) / groupSize",
    "main.go numGroups",
)
s = replace_once(
    s,
    '\tlog.Printf("[КЛИЕНТ] Воркеров: %d (групп: %d, по %d)", *numW, numGroups, workersPerGroup)',
    '\tlog.Printf("[КЛИЕНТ] Воркеров: %d (групп: %d, по %d)", *numW, numGroups, groupSize)',
    "main.go workers log",
)
s = replace_once(
    s,
    "\tvar wg sync.WaitGroup",
    "\tif activeVkAuthMode == vkAuthModeTeams {\n\t\tenableTeamsUseTracking()\n\t}\n\n\tvar wg sync.WaitGroup",
    "main.go enableTeamsUseTracking",
)
s = replace_once(
    s,
    """\t\tstartIdx := g * workersPerGroup
\t\tendIdx := startIdx + workersPerGroup
\t\tif endIdx > *numW {
\t\t\tendIdx = *numW
\t\t}
\t\tgroupSize := endIdx - startIdx
\t\tif groupSize <= 0 {
\t\t\tcontinue
\t\t}

\t\tids := make([]int, groupSize)""",
    """\t\tstartIdx := g * groupSize
\t\tendIdx := startIdx + groupSize
\t\tif endIdx > *numW {
\t\t\tendIdx = *numW
\t\t}
\t\tthisGroupSize := endIdx - startIdx
\t\tif thisGroupSize <= 0 {
\t\t\tcontinue
\t\t}

\t\tids := make([]int, thisGroupSize)""",
    "main.go group slice sizing",
)
p.write_text(s, encoding="utf-8", newline="\n")

# 7. bridge_config.go: teams_cache, account_per_hash, unified obfs, empty hashes + 54 workers for teams, flag forwarding.
p = root / "bridge_config.go"
s = p.read_text(encoding="utf-8").replace("\r\n", "\n")
s = replace_once(
    s,
    '\tVKAuth string `json:"vk_auth"`',
    '\tVKAuth         string `json:"vk_auth"`\n\tTeamsCache     string `json:"teams_cache"`\n\tAccountPerHash int    `json:"account_per_hash"`',
    "bridge_config.go struct fields",
)
s = replace_once(
    s,
    """\tif len(c.Hashes) == 0 || len(c.Hashes) > 6 {
\t\treturn nil, fmt.Errorf("one to six VK hashes required")
\t}""",
    """\tif (c.VKAuth != "teams" && len(c.Hashes) == 0) || len(c.Hashes) > 6 {
\t\treturn nil, fmt.Errorf("one to six VK hashes required")
\t}""",
    "bridge_config.go allow empty hashes for teams",
)
s = replace_once(
    s,
    """\tperHash := 27
\tif c.TurnAccount != nil {
\t\tperHash = workersPerGroup
\t}
\tc.Workers = max(9, min(c.Workers, len(c.Hashes)*perHash)) / 9 * 9""",
    """\tif c.VKAuth == "teams" {
\t\tc.Workers = max(9, min(c.Workers, 54)) / 9 * 9
\t} else if c.VKAuth == "account" && c.TurnAccount == nil {
\t\tperHash := clampAccountPerHash(c.AccountPerHash)
\t\tc.Workers = max(1, min(c.Workers, len(c.Hashes)*perHash))
\t} else {
\t\tperHash := 27
\t\tif c.TurnAccount != nil {
\t\t\tperHash = workersPerGroup
\t\t}
\t\tc.Workers = max(9, min(c.Workers, len(c.Hashes)*perHash)) / 9 * 9
\t}""",
    "bridge_config.go worker sizing",
)
s = replace_once(
    s,
    '\tif c.Obfs != "audio" && c.Obfs != "video" {',
    '\tif c.Obfs != "audio" && c.Obfs != "video" && c.Obfs != "unified" {',
    "bridge_config.go obfs unified",
)
s = replace_once(
    s,
    '"vk-auth": c.VKAuth, "vk-anon-path": c.VKAnonPath,',
    '"vk-auth": c.VKAuth, "vk-anon-path": c.VKAnonPath, "teams-cache": c.TeamsCache,',
    "bridge_config.go forward teams-cache flag",
)
s = replace_once(
    s,
    """\tif c.TurnTransport != "" {
\t\tvalues["turn-transport"] = c.TurnTransport
\t}""",
    """\tif c.TurnTransport != "" {
\t\tvalues["turn-transport"] = c.TurnTransport
\t}
\tif c.AccountPerHash > 0 {
\t\tvalues["account-per-hash"] = strconv.Itoa(c.AccountPerHash)
\t}""",
    "bridge_config.go forward account-per-hash",
)
p.write_text(s, encoding="utf-8", newline="\n")

# 8. csqtt_bridge.go: allow empty hashes + 1..54 workers in teams mode.
# Note: on Android, prepare_csqtt_teams_mobile.py already translates vk_auth, teams_cache and --exact-workers
# from CSQTT_CONFIG_FILE inside rust-client/main.rs, so passing them again on CLI would fail clap duplicate-arg checks.
p = root / "csqtt_bridge.go"
s = p.read_text(encoding="utf-8").replace("\r\n", "\n")
s = replace_once(
    s,
    'if (!automaticJS && len(c.Hashes) < 1) || len(c.Hashes) > 6 || (c.HashSource == "auto_js" && !automaticJS) {',
    'teamsMode := c.VKAuth == "teams" && c.ProtocolVariant != "compat"\n\tif (!automaticJS && !teamsMode && len(c.Hashes) < 1) || len(c.Hashes) > 6 || (c.HashSource == "auto_js" && !automaticJS) {',
    "csqtt_bridge.go teams hashes check",
)
s = replace_once(
    s,
    'if c.Workers <= 5 { c.Workers = 5 } else { c.Workers = max(5, min(c.Workers, 100)/10*10) }',
    'if teamsMode {\n\t\tc.Workers = max(1, min(c.Workers, 54))\n\t} else if c.Workers <= 5 { c.Workers = 5 } else { c.Workers = max(5, min(c.Workers, 100)/10*10) }',
    "csqtt_bridge.go workers normalization",
)
s = replace_once(
    s,
    '\tcase config = <-configs:\n\tcase <-done:\n\t\treturn errors.New("CSQTT transport stopped before tunnel was ready")',
    '\tcase config = <-configs:\n\tcase <-done:\n\t\t<-scanDone\n\t\treturn errors.New("CSQTT transport stopped before tunnel was ready")',
    "csqtt_bridge.go await scanDone on early exit",
)
s = replace_once(
    s,
    '\tworkerReady, configSent := false, false',
    '\tworkerReady, configSent := false, false\n\tvar startupTail []string',
    "csqtt_bridge.go startupTail buffer",
)
s = replace_once(
    s,
    '        if hint := mobileCSQTTHint(line); hint != "" { fmt.Println(hint) }',
    '''        if hint := mobileCSQTTHint(line); hint != "" { fmt.Println(hint) }
\t\tif !configSent {
\t\t\ttrimmed := strings.TrimSpace(line)
\t\t\tif trimmed != "" && !strings.HasPrefix(trimmed, "__CSQTT_EVENT__|") &&
\t\t\t\t!strings.Contains(trimmed, "CAPTCHA_SOLVE|") && !strings.Contains(trimmed, "VK_AUTH_REQUIRED|") &&
\t\t\t\t!strings.Contains(trimmed, "--vk=") && !strings.Contains(trimmed, "vk_access_token") &&
\t\t\t\t!strings.Contains(trimmed, "password") {
\t\t\t\tif len(trimmed) > 240 {
\t\t\t\t\ttrimmed = trimmed[:240]
\t\t\t\t}
\t\t\t\tstartupTail = append(startupTail, trimmed)
\t\t\t\tif len(startupTail) > 8 {
\t\t\t\t\tstartupTail = startupTail[len(startupTail)-8:]
\t\t\t\t}
\t\t\t}
\t\t}''',
    "csqtt_bridge.go collect startup tail",
)
s = replace_once(
    s,
    '''\t\t// Raw transport logs may contain hashes and captcha session tokens.
\t\t// Only explicit public lifecycle messages are emitted by this adapter.
\t}
}''',
    '''\t\t// Raw transport logs may contain hashes and captcha session tokens.
\t\t// Only explicit public lifecycle messages are emitted by this adapter.
\t}
\tif !configSent && ctx.Err() == nil && len(startupTail) > 0 {
\t\tfor _, detail := range startupTail {
\t\t\tfmt.Println("[CSQTT] " + detail)
\t\t}
\t}
}''',
    "csqtt_bridge.go flush startupTail before Ready",
)
s = replace_once(
    s,
    '\tcommand.Args = append(command.Args, "--tun-uds", ipc.path)',
    '''\tcommand.Args = append(command.Args, "--tun-uds", ipc.path)
\tif runtime.GOOS != "android" && c.ProtocolVariant != "compat" {
\t\tif c.VKAuth == "teams" {
\t\t\tcommand.Args = append(command.Args, "--vk-auth-mode", "teams", "--exact-workers")
\t\t\tif c.TeamsCache != "" {
\t\t\t\tcommand.Args = append(command.Args, "--teams-cache", c.TeamsCache)
\t\t\t}
\t\t} else if c.VKAuth == "account" && c.HashSource != "auto_js" {
\t\t\tcommand.Args = append(command.Args, "--vk-auth-mode", "account")
\t\t}
\t}''',
    "csqtt_bridge.go pass vk-auth-mode / teams-cache on desktop only",
)
p.write_text(s, encoding="utf-8", newline="\n")

# 9. Regression tests covering qWDTT 1.5.1 bridge integration (teams + unified + worker limits).
(root / "rawline_qwdtt151_test.go").write_text(
    '''package main

import (
\t"encoding/json"
\t"flag"
\t"os"
\t"path/filepath"
\t"testing"
)

func TestBridgeConfigAndCSQTT151TeamsAndUnified(t *testing.T) {
\tdir := t.TempDir()
\tqpath := filepath.Join(dir, "qwdtt-teams.json")
\tcpath := filepath.Join(dir, "csqtt-teams.json")
\tcache := filepath.Join(dir, "teams_creds.json")
\tqcfg, _ := json.Marshal(map[string]any{
\t\t"peer": "192.0.2.1:56000", "listen": "127.0.0.1:9000", "socks": "127.0.0.1:1080",
\t\t"socks_user": "u", "socks_pass": "p", "password": "secret", "device_id": "dev1",
\t\t"hashes": []string{}, "mode": "wg", "workers": 54, "obfs": "unified",
\t\t"vk_anon_path": "vkcalls", "captcha_mode": "auto", "vk_auth": "teams", "teams_cache": cache,
\t})
\tccfg, _ := json.Marshal(map[string]any{
\t\t"peer": "192.0.2.1:46000", "listen": "127.0.0.1:9000", "socks": "127.0.0.1:1080",
\t\t"socks_user": "u", "socks_pass": "p", "password": "secret", "device_id": "dev1",
\t\t"hashes": []string{}, "workers": 37, "obfs": "unified",
\t\t"vk_anon_path": "vkcalls", "captcha_mode": "auto", "vk_auth": "teams", "teams_cache": cache,
\t})
\tif err := os.WriteFile(qpath, qcfg, 0600); err != nil {
\t\tt.Fatal(err)
\t}
\tcfg, err := readBridgeConfig(qpath)
\tif err != nil || cfg.VKAuth != "teams" || cfg.TeamsCache != cache || cfg.Obfs != "unified" || cfg.Workers != 54 {
\t\tt.Fatalf("readBridgeConfig teams/unified: %+v %v", cfg, err)
\t}
\tif err := os.WriteFile(cpath, ccfg, 0600); err != nil {
\t\tt.Fatal(err)
\t}
\tcsqttCfg, err := readCSQTTConfig(cpath)
\tif err != nil || csqttCfg.VKAuth != "teams" || csqttCfg.TeamsCache != cache || csqttCfg.Workers != 37 {
\t\tt.Fatalf("readCSQTTConfig teams: %+v %v", csqttCfg, err)
\t}
\tif f := flag.Lookup("teams-cache"); f != nil {
\t\t_ = f
\t}
}
''',
    encoding="utf-8",
    newline="\n",
)
print("prepare_qwdtt151.py applied cleanly")
