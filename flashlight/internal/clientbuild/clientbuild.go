// Package clientbuild reads the optional client build and clock headers.
// Experimental: the results are only logged, never enforced.
package clientbuild

import (
	"crypto/hmac"
	"encoding/base64"
	"encoding/json/v2"
	"fmt"
	"strconv"
	"strings"
	"time"

	"github.com/Amund211/prism/flashlight/internal/signing"
)

type Status string

const (
	StatusMissing      Status = "missing"
	StatusMalformed    Status = "malformed"
	StatusUnconfigured Status = "unconfigured"
	StatusUnknownKey   Status = "unknown_key"
	StatusInvalid      Status = "invalid"
	StatusValid        Status = "valid"
)

type KeyID struct {
	Client  string
	Version string
}

func (k KeyID) String() string {
	return k.Client + ":" + k.Version
}

// ParseKeys parses lines of "<client> <version> <base64 key>".
func ParseKeys(lines []string) (map[KeyID][]byte, error) {
	keys := make(map[KeyID][]byte, len(lines))
	for i, line := range lines {
		fields := strings.Fields(line)
		if len(fields) == 0 {
			continue
		}
		if len(fields) != 3 {
			return nil, fmt.Errorf("key line %d: want 3 fields, got %d", i, len(fields))
		}
		id := KeyID{Client: fields[0], Version: fields[1]}
		if strings.ContainsAny(id.Client+id.Version, ".:") {
			return nil, fmt.Errorf("key line %d: client and version must not contain '.' or ':'", i)
		}
		parsed, err := signing.ParseKeys([]string{fields[2]})
		if err != nil {
			return nil, fmt.Errorf("key line %d: %w", i, err)
		}
		if _, ok := keys[id]; ok {
			return nil, fmt.Errorf("key line %d: duplicate key %s", i, id)
		}
		keys[id] = parsed[0]
	}
	return keys, nil
}

type namedKey struct {
	name string
	key  []byte
}

// parseBuildKeys parses lines of "<name> <base64 key>".
func parseBuildKeys(lines []string) ([]namedKey, error) {
	keys := make([]namedKey, 0, len(lines))
	for i, line := range lines {
		fields := strings.Fields(line)
		if len(fields) == 0 {
			continue
		}
		if len(fields) != 2 {
			return nil, fmt.Errorf("build key line %d: want 2 fields, got %d", i, len(fields))
		}
		for _, existing := range keys {
			if existing.name == fields[0] {
				return nil, fmt.Errorf("build key line %d: duplicate name %s", i, fields[0])
			}
		}
		parsed, err := signing.ParseKeys([]string{fields[1]})
		if err != nil {
			return nil, fmt.Errorf("build key line %d: %w", i, err)
		}
		keys = append(keys, namedKey{name: fields[0], key: parsed[0]})
	}
	return keys, nil
}

type Checker struct {
	buildKeys []namedKey
	keys      map[KeyID][]byte
	now       func() time.Time
}

// NewChecker accepts no keys, which leaves the corresponding checks
// unconfigured.
func NewChecker(buildKeyLines []string, keyLines []string, now func() time.Time) (*Checker, error) {
	buildKeys, err := parseBuildKeys(buildKeyLines)
	if err != nil {
		return nil, err
	}
	keys, err := ParseKeys(keyLines)
	if err != nil {
		return nil, err
	}
	return &Checker{buildKeys: buildKeys, keys: keys, now: now}, nil
}

type Result struct {
	BuildStatus  Status
	BuildClient  string
	BuildVersion string
	BuildOS      string
	BuildSHA     string
	BuildTime    int64
	BuildKey     string
	// BuildKeyName is the name of the build key that signed the value.
	BuildKeyName string
	// BuildAge is now - BuildTime, in seconds.
	BuildAge int64

	TimeStatus     Status
	TimeKeyClient  string
	TimeKeyVersion string
	SignedTime     int64
	Diff           int64
	AbsDiff        int64

	// KeyMatches: the build value names the key that signed the time value.
	KeyMatches bool
	// ClientMatches: the build value agrees with the client type/version headers.
	ClientMatches bool
}

type buildPayload struct {
	Client  string `json:"c"`
	Version string `json:"v"`
	OS      string `json:"os"`
	SHA     string `json:"sha"`
	Time    int64  `json:"t"`
	Key     string `json:"k"`
}

var encoding = base64.RawURLEncoding

func truncate(s string) string {
	return fmt.Sprintf("%.50s", s)
}

func (c *Checker) Check(build, clientTime, clientType, clientVersion string) Result {
	if c == nil {
		return Result{BuildStatus: StatusUnconfigured, TimeStatus: StatusUnconfigured}
	}
	result := Result{}
	c.checkBuild(build, &result)
	c.checkTime(clientTime, &result)

	if result.BuildStatus == StatusValid {
		result.ClientMatches = result.BuildClient == clientType && result.BuildVersion == clientVersion
		if result.TimeStatus == StatusValid {
			timeKey := KeyID{Client: result.TimeKeyClient, Version: result.TimeKeyVersion}
			result.KeyMatches = result.BuildKey == timeKey.String()
		}
	}
	return result
}

func (c *Checker) checkBuild(value string, result *Result) {
	if value == "" {
		result.BuildStatus = StatusMissing
		return
	}
	encodedPayload, encodedMAC, ok := strings.Cut(value, ".")
	if !ok {
		result.BuildStatus = StatusMalformed
		return
	}
	mac, err := encoding.DecodeString(encodedMAC)
	if err != nil {
		result.BuildStatus = StatusMalformed
		return
	}
	rawPayload, err := encoding.DecodeString(encodedPayload)
	if err != nil {
		result.BuildStatus = StatusMalformed
		return
	}
	if len(c.buildKeys) == 0 {
		result.BuildStatus = StatusUnconfigured
		return
	}
	for _, buildKey := range c.buildKeys {
		if hmac.Equal(signing.Sign(buildKey.key, "b1:"+encodedPayload), mac) {
			result.BuildKeyName = buildKey.name
			break
		}
	}
	if result.BuildKeyName == "" {
		result.BuildStatus = StatusInvalid
		return
	}
	var payload buildPayload
	if err := json.Unmarshal(rawPayload, &payload); err != nil {
		result.BuildStatus = StatusInvalid
		return
	}
	result.BuildStatus = StatusValid
	result.BuildClient = truncate(payload.Client)
	result.BuildVersion = truncate(payload.Version)
	result.BuildOS = truncate(payload.OS)
	result.BuildSHA = truncate(payload.SHA)
	result.BuildTime = payload.Time
	result.BuildAge = c.now().Unix() - payload.Time
	result.BuildKey = truncate(payload.Key)
}

func (c *Checker) checkTime(value string, result *Result) {
	if value == "" {
		result.TimeStatus = StatusMissing
		return
	}
	parts := strings.Split(value, ".")
	if len(parts) != 4 {
		result.TimeStatus = StatusMalformed
		return
	}
	id := KeyID{Client: parts[0], Version: parts[1]}
	signedTime, err := strconv.ParseInt(parts[2], 10, 64)
	if err != nil {
		result.TimeStatus = StatusMalformed
		return
	}
	mac, err := encoding.DecodeString(parts[3])
	if err != nil {
		result.TimeStatus = StatusMalformed
		return
	}
	result.TimeKeyClient = truncate(id.Client)
	result.TimeKeyVersion = truncate(id.Version)
	key, ok := c.keys[id]
	if !ok {
		result.TimeStatus = StatusUnknownKey
		return
	}
	if !hmac.Equal(signing.Sign(key, "t1:"+id.String()+":"+parts[2]), mac) {
		result.TimeStatus = StatusInvalid
		return
	}
	result.TimeStatus = StatusValid
	result.SignedTime = signedTime
	result.Diff = c.now().Unix() - signedTime
	result.AbsDiff = max(result.Diff, -result.Diff)
}
