// Command rawline-olcrtc owns one olcRTC session and its local SOCKS listener
// for RawlineMobile. The listener requires the per-launch credentials the app
// generates and opens only after the link to the server is up.
package main

import (
	"bufio"
	"context"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log"
	"net"
	"os"
	"os/signal"
	"regexp"
	"strconv"
	"strings"
	"time"

	"github.com/openlibrecommunity/olcrtc/internal/auth/vkcalls"
	"github.com/openlibrecommunity/olcrtc/internal/engine"
	"github.com/openlibrecommunity/olcrtc/internal/logger"
	"github.com/openlibrecommunity/olcrtc/pkg/olcrtc/client"
)

var saluteJazzRoomRE = regexp.MustCompile(`^[a-z0-9]{4,16}:[a-z0-9]{4,16}$`)

type config struct {
	Provider    string                     `json:"provider"`
	Transport   string                     `json:"transport"`
	Room        string                     `json:"room"`
	Reserve     string                     `json:"reserve"`
	RoomExp     int64                      `json:"room_exp"`
	ReserveExp  int64                      `json:"reserve_exp"`
	Key         string                     `json:"key"`
	Token       string                     `json:"token"`
	Channel     string                     `json:"channel"`
	DNS         string                     `json:"dns"`
	DeviceID    string                     `json:"device_id"`
	SOCKS       string                     `json:"socks"`
	SOCKSUser   string                     `json:"socks_user"`
	SOCKSPass   string                     `json:"socks_pass"`
	DTLSProfile string                     `json:"dtls_profile"`
	UDPEnabled  bool                       `json:"udp_enabled"`
	VKAuth      string                     `json:"vk_auth"`
	CredsFile   string                     `json:"vk_creds_file"`
	Options     map[string]json.RawMessage `json:"options"`
}

func number(options map[string]json.RawMessage, key string, fallback, min, max int) (int, error) {
	raw, exists := options[key]
	if !exists {
		return fallback, nil
	}
	var value int
	if err := json.Unmarshal(raw, &value); err != nil {
		var text string
		if json.Unmarshal(raw, &text) != nil {
			return 0, errors.New("invalid numeric transport option")
		}
		var err error
		value, err = strconv.Atoi(text)
		if err != nil {
			return 0, errors.New("invalid numeric transport option")
		}
	}
	if value < min || value > max {
		return 0, errors.New("transport option out of range")
	}
	return value, nil
}
func text(options map[string]json.RawMessage, key, fallback string) string {
	raw, ok := options[key]
	if !ok {
		return fallback
	}
	var s string
	if json.Unmarshal(raw, &s) != nil {
		return ""
	}
	return s
}
func makeClient(c config) (client.Config, error) {
	if len(c.SOCKSUser) < 1 || len(c.SOCKSUser) > 255 || len(c.SOCKSPass) < 1 || len(c.SOCKSPass) > 255 {
		return client.Config{}, errors.New("authenticated bridge required")
	}
	key, err := hex.DecodeString(c.Key)
	if err != nil || len(key) != 32 {
		return client.Config{}, errors.New("invalid encryption key")
	}
	if err = engine.ValidateDTLSProfile(engine.DTLSProfile(c.DTLSProfile)); err != nil {
		return client.Config{}, err
	}
	vkAuthMode := strings.ToLower(strings.TrimSpace(c.VKAuth))
	if vkAuthMode != "" && vkAuthMode != "teams" && vkAuthMode != "account" && vkAuthMode != "anonymous" {
		return client.Config{}, errors.New("invalid vk_auth mode")
	}
	if c.Provider == "vkcalls" && vkAuthMode == "" {
		vkAuthMode = "teams"
	}
	host, port, err := net.SplitHostPort(c.SOCKS)
	n, _ := strconv.Atoi(port)
	roomEmptyAllowed := c.Provider == "vkcalls" && vkAuthMode == "teams"
	if err != nil || host != "127.0.0.1" || n < 1 || n > 65535 || c.DeviceID == "" ||
		(!roomEmptyAllowed && strings.TrimSpace(c.Room) == "") ||
		strings.ContainsAny(c.Room, "\r\n") || strings.ContainsAny(c.Reserve, "\r\n") {
		return client.Config{}, errors.New("invalid local session configuration")
	}
	token := ""
	switch c.Provider {
	case "jitsi":
		if c.Transport != "datachannel" && c.Transport != "vp8channel" && c.Transport != "seichannel" && c.Transport != "videochannel" {
			return client.Config{}, errors.New("unsupported Jitsi transport")
		}
	case "telemost":
		if c.Transport != "vp8channel" && c.Transport != "videochannel" {
			return client.Config{}, errors.New("unsupported Telemost transport")
		}
	case "wbstream":
		if c.Transport != "datachannel" && c.Transport != "vp8channel" && c.Transport != "seichannel" && c.Transport != "videochannel" {
			return client.Config{}, errors.New("unsupported WB Stream transport")
		}
		if c.Transport == "datachannel" && c.Token == "" {
			return client.Config{}, errors.New("WB Stream DataChannel requires a publish token")
		}
		token = c.Token
	case "salutejazz":
		if c.Transport != "datachannel" {
			return client.Config{}, errors.New("unsupported SaluteJazz transport")
		}
		if !saluteJazzRoomRE.MatchString(c.Room) {
			return client.Config{}, errors.New("invalid SaluteJazz room format, expected <code>:<password>")
		}
	case "vkcalls":
		if c.Transport != "vp8channel" {
			return client.Config{}, errors.New("unsupported VK Calls transport")
		}
	case "mtslink":
		if c.Transport != "vp8channel" {
			return client.Config{}, errors.New("unsupported MTS Link transport")
		}
	case "dion":
		if c.Transport != "vp8channel" {
			return client.Config{}, errors.New("unsupported DION transport")
		}
	case "max":
		if c.Transport != "datachannel" {
			return client.Config{}, errors.New("unsupported MAX transport")
		}
		if strings.TrimSpace(c.Token) == "" {
			return client.Config{}, errors.New("MAX DataChannel requires a token")
		}
		token = c.Token
	case "ktalk":
		if c.Transport != "datachannel" {
			return client.Config{}, errors.New("unsupported Kontur Talk transport")
		}
	default:
		return client.Config{}, errors.New("unknown service")
	}
	if _, _, err = net.SplitHostPort(c.DNS); err != nil {
		return client.Config{}, errors.New("invalid DNS resolver")
	}
	cfg := client.Config{
		Provider:       c.Provider,
		Transport:      c.Transport,
		RoomURL:        c.Room,
		ReserveRoomURL: c.Reserve,
		PrimaryExp:     c.RoomExp,
		ReserveExp:     c.ReserveExp,
		KeyHex:         c.Key,
		ProviderToken:  token,
		ChannelID:      c.Channel,
		DNSServer:      c.DNS,
		LocalAddr:      c.SOCKS,
		SOCKSUser:      c.SOCKSUser,
		SOCKSPass:      c.SOCKSPass,
		DeviceID:       c.DeviceID,
		DTLSProfile:    engine.DTLSProfile(c.DTLSProfile),
		UDPDisabled:    !c.UDPEnabled,
		Liveness:       client.LivenessConfig{Interval: 10 * time.Second, Timeout: 15 * time.Second, Failures: 4},
	}
	if c.Provider == "vkcalls" {
		cfg.VKAuth = vkAuthMode
		cfg.OnRoomSync = emitRoomSync
	}
	get := func(key string, def, min, max int) int {
		v, e := number(c.Options, key, def, min, max)
		if e != nil {
			err = e
		}
		return v
	}
	switch c.Transport {
	case "datachannel":
	case "vp8channel":
		cfg.TransportOptions = client.VP8Options{FPS: get("vp8-fps", 30, 1, 120), BatchSize: get("vp8-batch", 64, 1, 64)}
	case "seichannel":
		cfg.TransportOptions = client.SEIOptions{FPS: get("fps", 30, 1, 120), BatchSize: get("batch", 64, 1, 64), FragmentSize: get("frag", 900, 1, 65535), AckTimeoutMS: get("ack-ms", 2000, 1, 60000)}
	case "videochannel":
		codec := text(c.Options, "video-codec", "qrcode")
		width := 1920
		if codec == "tile" {
			width = 1080
		}
		v := client.VideoOptions{Width: get("video-w", width, 1, 4096), Height: get("video-h", 1080, 1, 4096), FPS: get("video-fps", 30, 1, 120), QRSize: get("video-qr-size", 0, 0, 65535), QRRecovery: text(c.Options, "video-qr-recovery", "low"), Codec: codec, TileModule: get("video-tile-module", 4, 1, 270), TileRS: get("video-tile-rs", 0, 0, 200)}
		if v.Codec != "qrcode" && v.Codec != "tile" {
			return cfg, errors.New("unknown video codec")
		}
		if v.Codec == "tile" && (v.Width != 1080 || v.Height != 1080) {
			return cfg, errors.New("tile requires 1080x1080")
		}
		if v.QRRecovery != "low" && v.QRRecovery != "medium" && v.QRRecovery != "high" && v.QRRecovery != "highest" {
			return cfg, errors.New("invalid QR recovery")
		}
		cfg.TransportOptions = v
	default:
		return cfg, errors.New("unknown transport")
	}
	return cfg, err
}
func emitRoomSync(primary string, primaryExp int64, reserve string, reserveExp int64) {
	b, err := json.Marshal(struct {
		Room       string `json:"room"`
		RoomExp    int64  `json:"room_exp"`
		Reserve    string `json:"reserve"`
		ReserveExp int64  `json:"reserve_exp"`
	}{
		Room:       primary,
		RoomExp:    primaryExp,
		Reserve:    reserve,
		ReserveExp: reserveExp,
	})
	if err == nil {
		fmt.Printf("[OLCRTC_ROOMS] %s\n", string(b))
	}
}

func run() int {
	if len(os.Args) != 3 || os.Args[1] != "--rawline-config" {
		fmt.Fprintln(os.Stderr, "olcRTC: expected private configuration file")
		return 1
	}
	f, err := os.Open(os.Args[2])
	if err != nil {
		return 1
	}
	defer f.Close()
	data, err := io.ReadAll(io.LimitReader(f, 65537))
	if err != nil || len(data) > 65536 {
		return 1
	}
	var c config
	if json.Unmarshal(data, &c) != nil {
		return 1
	}
	cfg, err := makeClient(c)
	if err != nil {
		fmt.Fprintln(os.Stderr, "olcRTC: configuration rejected")
		return 1
	}
	// Provider logs to stderr so Rawline captures status and errors.
	logger.SetVerbose(true)
	log.SetOutput(os.Stderr)
	if cfg.Provider == "vkcalls" {
		vkcalls.SetVKAuthMode(cfg.VKAuth)
		if strings.TrimSpace(c.CredsFile) != "" {
			if err := vkcalls.LoadCredsFile(c.CredsFile); err != nil {
				fmt.Fprintf(os.Stderr, "olcRTC: creds file failed: %v\n", err)
				return 1
			}
		}
	}
	ctx, cancel := signal.NotifyContext(context.Background(), os.Interrupt)
	defer cancel()
	go func() {
		scanner := bufio.NewScanner(os.Stdin)
		scanner.Buffer(make([]byte, 4096), 256*1024)
		for scanner.Scan() {
			line := scanner.Text()
			if strings.TrimSpace(line) == "STOP" {
				cancel()
				return
			}
			if cfg.Provider == "vkcalls" {
				vkcalls.HandleCredsStdinLine(line)
			}
		}
		cancel()
	}()
	if err = client.New(cfg).RunWithReady(ctx, func() { fmt.Println("[OLCRTC] READY") }); err != nil && ctx.Err() == nil {
		fmt.Fprintf(os.Stderr, "olcRTC: session failed: %v\n", err)
		return 1
	}
	return 0
}
func main() {
	os.Exit(run())
}
