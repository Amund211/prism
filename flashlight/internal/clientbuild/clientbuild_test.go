package clientbuild_test

import (
	"testing"
	"time"

	"github.com/stretchr/testify/require"

	"github.com/Amund211/prism/flashlight/internal/clientbuild"
)

const (
	testKey      = "AQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQE="
	testBuildKey = "AgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgI="
	testTime     = "prism.1.1766000000.1-jiy0IUhftI3Tq3yJ2KgdUZEqjAuZz8tOjthAR5DC0"
	testBuild    = "eyJjIjoicHJpc20iLCJ2IjoidjEuMTMuMCIsIm9zIjoid2luZG93cyIsInNoYSI6ImFiYzEyMyIsInQiOjE3NjU5MDAwMDAsImsiOiJwcmlzbToxIn0.eep1jVsTY9HCBFQYK2457KcnkjkZquEh9Mvek3l4rDA"
	// The same payload, signed with testKey
	testDevBuild = "eyJjIjoicHJpc20iLCJ2IjoidjEuMTMuMCIsIm9zIjoid2luZG93cyIsInNoYSI6ImFiYzEyMyIsInQiOjE3NjU5MDAwMDAsImsiOiJwcmlzbToxIn0.xAaBWwm5clxZpn04XqbKM3O71G_ZEujtepzRSzwIFco"
)

func newChecker(t *testing.T, now time.Time) *clientbuild.Checker {
	t.Helper()
	checker, err := clientbuild.NewChecker(
		[]string{"release " + testBuildKey, "dev " + testKey},
		[]string{"prism 1 " + testKey},
		func() time.Time { return now },
	)
	require.NoError(t, err)
	return checker
}

func TestParseKeys(t *testing.T) {
	t.Parallel()

	t.Run("parses lines", func(t *testing.T) {
		t.Parallel()
		keys, err := clientbuild.ParseKeys([]string{
			"prism\t1\t" + testKey,
			"",
			"rainbow  2  " + testBuildKey,
		})
		require.NoError(t, err)
		require.Len(t, keys, 2)
		require.Contains(t, keys, clientbuild.KeyID{Client: "prism", Version: "1"})
		require.Contains(t, keys, clientbuild.KeyID{Client: "rainbow", Version: "2"})
	})

	t.Run("rejects bad lines", func(t *testing.T) {
		t.Parallel()
		for _, line := range []string{
			"prism 1",
			"prism 1 notbase64!",
			"prism 1 AQEB",
			"prism 1 " + testKey + " extra",
			"pri.sm 1 " + testKey,
		} {
			_, err := clientbuild.ParseKeys([]string{line})
			require.Error(t, err, line)
		}
	})

	t.Run("rejects duplicates", func(t *testing.T) {
		t.Parallel()
		_, err := clientbuild.ParseKeys([]string{"prism 1 " + testKey, "prism 1 " + testBuildKey})
		require.Error(t, err)
	})

	t.Run("empty is ok", func(t *testing.T) {
		t.Parallel()
		keys, err := clientbuild.ParseKeys(nil)
		require.NoError(t, err)
		require.Empty(t, keys)
	})
}

func TestNewChecker(t *testing.T) {
	t.Parallel()

	t.Run("rejects bad build keys", func(t *testing.T) {
		t.Parallel()
		for _, lines := range [][]string{
			{"release AQEB"},
			{testBuildKey},
			{"release " + testBuildKey + " extra"},
			{"release " + testBuildKey, "release " + testKey},
		} {
			_, err := clientbuild.NewChecker(lines, nil, time.Now)
			require.Error(t, err, lines)
		}
	})

	t.Run("allows no keys at all", func(t *testing.T) {
		t.Parallel()
		checker, err := clientbuild.NewChecker(nil, nil, time.Now)
		require.NoError(t, err)
		result := checker.Check(testBuild, testTime, "prism", "v1.13.0")
		require.Equal(t, clientbuild.StatusUnconfigured, result.BuildStatus)
		require.Equal(t, clientbuild.StatusUnknownKey, result.TimeStatus)
	})
}

func TestCheckTime(t *testing.T) {
	t.Parallel()

	signedAt := time.Unix(1766000000, 0)

	t.Run("valid, server ahead", func(t *testing.T) {
		t.Parallel()
		result := newChecker(t, signedAt.Add(5*time.Second)).Check("", testTime, "", "")
		require.Equal(t, clientbuild.StatusValid, result.TimeStatus)
		require.Equal(t, "prism", result.TimeKeyClient)
		require.Equal(t, "1", result.TimeKeyVersion)
		require.Equal(t, int64(1766000000), result.SignedTime)
		require.Equal(t, int64(5), result.Diff)
		require.Equal(t, int64(5), result.AbsDiff)
	})

	t.Run("valid, client ahead", func(t *testing.T) {
		t.Parallel()
		result := newChecker(t, signedAt.Add(-3600*time.Second)).Check("", testTime, "", "")
		require.Equal(t, clientbuild.StatusValid, result.TimeStatus)
		require.Equal(t, int64(-3600), result.Diff)
		require.Equal(t, int64(3600), result.AbsDiff)
	})

	cases := map[string]struct {
		value  string
		status clientbuild.Status
	}{
		"missing":       {"", clientbuild.StatusMissing},
		"too few parts": {"prism.1.1766000000", clientbuild.StatusMalformed},
		"bad time":      {"prism.1.abc.1-jiy0IUhftI3Tq3yJ2KgdUZEqjAuZz8tOjthAR5DC0", clientbuild.StatusMalformed},
		"bad mac":       {"prism.1.1766000000.!!!", clientbuild.StatusMalformed},
		"unknown key":   {"prism.2.1766000000.1-jiy0IUhftI3Tq3yJ2KgdUZEqjAuZz8tOjthAR5DC0", clientbuild.StatusUnknownKey},
		"wrong time":    {"prism.1.1766000001.1-jiy0IUhftI3Tq3yJ2KgdUZEqjAuZz8tOjthAR5DC0", clientbuild.StatusInvalid},
		"wrong mac":     {"prism.1.1766000000.2-jiy0IUhftI3Tq3yJ2KgdUZEqjAuZz8tOjthAR5DC0", clientbuild.StatusInvalid},
	}
	for name, tc := range cases {
		t.Run(name, func(t *testing.T) {
			t.Parallel()
			result := newChecker(t, signedAt).Check("", tc.value, "", "")
			require.Equal(t, tc.status, result.TimeStatus)
		})
	}
}

func TestCheckBuild(t *testing.T) {
	t.Parallel()

	now := time.Unix(1766000000, 0)

	t.Run("valid", func(t *testing.T) {
		t.Parallel()
		result := newChecker(t, now).Check(testBuild, testTime, "prism", "v1.13.0")
		require.Equal(t, clientbuild.StatusValid, result.BuildStatus)
		require.Equal(t, "prism", result.BuildClient)
		require.Equal(t, "v1.13.0", result.BuildVersion)
		require.Equal(t, "windows", result.BuildOS)
		require.Equal(t, "abc123", result.BuildSHA)
		require.Equal(t, int64(1765900000), result.BuildTime)
		require.Equal(t, "prism:1", result.BuildKey)
		require.Equal(t, "release", result.BuildKeyName)
		require.Equal(t, int64(100000), result.BuildAge)
		require.True(t, result.KeyMatches)
		require.True(t, result.ClientMatches)
	})

	t.Run("valid with another build key", func(t *testing.T) {
		t.Parallel()
		result := newChecker(t, now).Check(testDevBuild, "", "prism", "v1.13.0")
		require.Equal(t, clientbuild.StatusValid, result.BuildStatus)
		require.Equal(t, "dev", result.BuildKeyName)
		require.Equal(t, "prism", result.BuildClient)
	})

	t.Run("mismatches", func(t *testing.T) {
		t.Parallel()
		result := newChecker(t, now).Check(testBuild, "", "prism", "v1.12.0")
		require.Equal(t, clientbuild.StatusValid, result.BuildStatus)
		require.False(t, result.KeyMatches)
		require.False(t, result.ClientMatches)
	})

	cases := map[string]struct {
		value  string
		status clientbuild.Status
	}{
		"missing":    {"", clientbuild.StatusMissing},
		"no dot":     {"abc", clientbuild.StatusMalformed},
		"bad base64": {"!!!.abc", clientbuild.StatusMalformed},
		"wrong mac":  {testBuild[:len(testBuild)-2] + "AA", clientbuild.StatusInvalid},
		"not json":   {"YWJj.eep1jVsTY9HCBFQYK2457KcnkjkZquEh9Mvek3l4rDA", clientbuild.StatusInvalid},
	}
	for name, tc := range cases {
		t.Run(name, func(t *testing.T) {
			t.Parallel()
			result := newChecker(t, now).Check(tc.value, "", "", "")
			require.Equal(t, tc.status, result.BuildStatus)
		})
	}
}

func TestCheckerNil(t *testing.T) {
	t.Parallel()
	var checker *clientbuild.Checker
	result := checker.Check(testBuild, testTime, "", "")
	require.Equal(t, clientbuild.StatusUnconfigured, result.BuildStatus)
	require.Equal(t, clientbuild.StatusUnconfigured, result.TimeStatus)
}
