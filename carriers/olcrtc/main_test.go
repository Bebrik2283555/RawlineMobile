package main

import (
	"encoding/json"
	"strings"
	"testing"

	"github.com/openlibrecommunity/olcrtc/internal/engine"
	"github.com/openlibrecommunity/olcrtc/pkg/olcrtc/client"
)

func fixture() config {
	return config{Provider: "jitsi", Transport: "datachannel", Room: "https://example.org/room", Key: strings.Repeat("01", 32), DNS: "8.8.8.8:53", SOCKS: "127.0.0.1:1080", SOCKSUser: "user", SOCKSPass: "pass", DeviceID: "persistent-test-device"}
}

func TestOptionsAndIdentity(t *testing.T) {
	for _, transport := range []string{"datachannel", "vp8channel", "seichannel", "videochannel"} {
		c := fixture()
		c.Transport = transport
		c.Options = map[string]json.RawMessage{"video-w": json.RawMessage(`"1080"`), "video-codec": json.RawMessage(`"tile"`)}
		got, err := makeClient(c)
		if err != nil {
			t.Fatalf("%s: %v", transport, err)
		}
		if got.DeviceID != c.DeviceID || got.RoomURL != c.Room || got.KeyHex != c.Key || got.LocalAddr != c.SOCKS {
			t.Fatal("session identity or endpoint changed")
		}
		if !got.UDPDisabled {
			t.Fatal("expected UDP associate disabled by default")
		}
		switch transport {
		case "vp8channel":
			if _, ok := got.TransportOptions.(client.VP8Options); !ok {
				t.Fatal("missing VP8 options")
			}
		case "seichannel":
			if _, ok := got.TransportOptions.(client.SEIOptions); !ok {
				t.Fatal("missing SEI options")
			}
		case "videochannel":
			if v, ok := got.TransportOptions.(client.VideoOptions); !ok || v.Codec != "tile" || v.Width != 1080 {
				t.Fatal("video options lost")
			}
		}
	}
}

func TestProviderMatrixAndOptions(t *testing.T) {
	valid := []config{
		func() config { c := fixture(); c.Provider = "telemost"; c.Transport = "vp8channel"; return c }(),
		func() config { c := fixture(); c.Provider = "telemost"; c.Transport = "videochannel"; return c }(),
		func() config { c := fixture(); c.Provider = "wbstream"; c.Transport = "vp8channel"; return c }(),
		func() config { c := fixture(); c.Provider = "wbstream"; c.Transport = "seichannel"; return c }(),
		func() config { c := fixture(); c.Provider = "wbstream"; c.Transport = "videochannel"; return c }(),
		func() config { c := fixture(); c.Provider = "wbstream"; c.Token = "pub"; return c }(),
		func() config { c := fixture(); c.Provider = "salutejazz"; c.Room = "abcd1234:pass5678"; return c }(),
		func() config {
			c := fixture()
			c.Provider = "vkcalls"
			c.Transport = "vp8channel"
			c.Room = "https://vk.com/call/join/abc"
			c.VKAuth = "account"
			return c
		}(),
		func() config {
			c := fixture()
			c.Provider = "vkcalls"
			c.Transport = "vp8channel"
			c.Room = ""
			c.VKAuth = "teams"
			return c
		}(),
		func() config {
			c := fixture()
			c.Provider = "mtslink"
			c.Transport = "vp8channel"
			c.Room = "https://my.mts-link.ru/j/123/456?ice=udp"
			return c
		}(),
		func() config {
			c := fixture()
			c.Provider = "mtslink"
			c.Transport = "vp8channel"
			c.Room = "https://my.mts-link.ru/j/123/456?ice=both"
			return c
		}(),
		func() config {
			c := fixture()
			c.Provider = "dion"
			c.Transport = "vp8channel"
			return c
		}(),
		func() config {
			c := fixture()
			c.Provider = "max"
			c.Room = "https://max.ru/joincall/abc"
			c.Token = "max-session"
			return c
		}(),
		func() config {
			c := fixture()
			c.Provider = "ktalk"
			c.Room = "https://acme.ktalk.ru/abcdefghijkl"
			return c
		}(),
	}
	for _, c := range valid {
		got, err := makeClient(c)
		if err != nil {
			t.Fatalf("expected valid config for %s/%s, got %v", c.Provider, c.Transport, err)
		}
		wantToken := c.Provider == "wbstream" || c.Provider == "max"
		if wantToken && got.ProviderToken != c.Token {
			t.Fatalf("token lost for %s", c.Provider)
		}
		if !wantToken && got.ProviderToken != "" {
			t.Fatalf("unexpected token forwarded for %s", c.Provider)
		}
	}

	c := fixture()
	c.Provider = "vkcalls"
	c.Transport = "vp8channel"
	c.Token = "stray-token"
	c.DTLSProfile = "chrome-linux-138-compat-v1"
	c.UDPEnabled = true
	got, err := makeClient(c)
	if err != nil {
		t.Fatal(err)
	}
	if got.ProviderToken != "" {
		t.Fatal("vkcalls must not receive a provider token")
	}
	if got.DTLSProfile != engine.DTLSProfileChrome138CompatV1 || got.UDPDisabled {
		t.Fatalf("unexpected dtls/udp mapping: %+v", got)
	}
	c.DTLSProfile = "off"
	if got, err = makeClient(c); err != nil || got.DTLSProfile != engine.DTLSProfileOff {
		t.Fatalf("dtls_profile off failed: %+v %v", got.DTLSProfile, err)
	}
	// Verify default vkcalls VKAuth ("teams"), reserve room, expirations, and OnRoomSync callback.
	c.Room = ""
	c.Reserve = "https://vk.com/call/join/reserve1"
	c.RoomExp = 1700000100
	c.ReserveExp = 1700000200
	if got, err = makeClient(c); err != nil {
		t.Fatalf("vkcalls teams default failed: %v", err)
	} else if got.VKAuth != "teams" || got.ReserveRoomURL != c.Reserve || got.PrimaryExp != c.RoomExp || got.ReserveExp != c.ReserveExp || got.OnRoomSync == nil {
		t.Fatalf("vkcalls teams fields mismatch: %+v", got)
	}
}

func TestRejectsUnsupportedAndUnsafeConfigurations(t *testing.T) {
	changes := []func(*config){
		func(c *config) { c.Provider = "unknown" },
		func(c *config) { c.Transport = "unknown" },
		func(c *config) { c.Provider = "telemost" },
		func(c *config) { c.Provider = "telemost"; c.Transport = "seichannel" },
		func(c *config) { c.Provider = "wbstream" },
		func(c *config) { c.Provider = "salutejazz"; c.Room = "https://jazz.sber.ru/abc" },
		func(c *config) { c.Provider = "salutejazz"; c.Room = "ab:12" },
		func(c *config) { c.Provider = "salutejazz"; c.Room = "abcd1234:pass5678"; c.Transport = "vp8channel" },
		func(c *config) { c.Provider = "vkcalls"; c.Transport = "datachannel" },
		func(c *config) { c.Provider = "vkcalls"; c.Transport = "vp8channel"; c.VKAuth = "invalid" },
		func(c *config) { c.Provider = "vkcalls"; c.Transport = "vp8channel"; c.VKAuth = "account"; c.Room = "" },
		func(c *config) { c.Provider = "mtslink"; c.Transport = "videochannel" },
		func(c *config) { c.Provider = "dion"; c.Transport = "datachannel" },
		func(c *config) { c.Provider = "max" },
		func(c *config) { c.Provider = "max"; c.Token = "   " },
		func(c *config) { c.Provider = "max"; c.Token = "tok"; c.Transport = "vp8channel" },
		func(c *config) { c.DTLSProfile = "invalid-profile" },
		func(c *config) { c.Room = "https://example.org/room\n" },
		func(c *config) { c.SOCKS = "0.0.0.0:1080" },
		func(c *config) { c.DeviceID = "" },
		func(c *config) { c.SOCKSPass = "" },
		func(c *config) { c.Key = "short" },
		func(c *config) {
			c.Transport = "videochannel"
			c.Options = map[string]json.RawMessage{"video-w": json.RawMessage(`1`), "video-codec": json.RawMessage(`"tile"`)}
		},
	}
	for _, change := range changes {
		c := fixture()
		change(&c)
		if _, err := makeClient(c); err == nil {
			t.Fatalf("invalid configuration accepted: %+v", c)
		}
	}
	c := fixture()
	c.Provider = "wbstream"
	c.Token = "test-publish-token"
	if _, err := makeClient(c); err != nil {
		t.Fatal("moderator-token mode rejected")
	}
}

func TestGhostlaneCallsUseVP8(t *testing.T) {
	for _, provider := range []string{"vkcalls", "mtslink", "dion"} {
		c := fixture()
		c.Provider = provider
		if _, err := makeClient(c); err == nil {
			t.Fatalf("%s accepted a data channel", provider)
		}
		c.Transport = "vp8channel"
		if _, err := makeClient(c); err != nil {
			t.Fatalf("%s rejected VP8 channel: %v", provider, err)
		}
	}
}

func TestKonturTalkUsesDataChannel(t *testing.T) {
	c := fixture()
	c.Provider, c.Room = "ktalk", "https://acme.ktalk.ru/abcdefghijkl"
	if _, err := makeClient(c); err != nil {
		t.Fatal(err)
	}
	c.Transport = "vp8channel"
	if _, err := makeClient(c); err == nil {
		t.Fatal("Kontur Talk accepted a VP8 channel")
	}
}
