package ports

import (
	"bytes"
	"context"
	"encoding/json/v2"
	"errors"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"

	"github.com/stretchr/testify/require"

	"github.com/Amund211/prism/flashlight/internal/clientbuild"
	"github.com/Amund211/prism/flashlight/internal/domain"
)

func clientBuildLogEntries(t *testing.T, buf *bytes.Buffer) []map[string]any {
	t.Helper()
	entries := []map[string]any{}
	for line := range bytes.SplitSeq(buf.Bytes(), []byte{'\n'}) {
		if len(line) == 0 {
			continue
		}
		var entry map[string]any
		require.NoError(t, json.Unmarshal(line, &entry))
		if entry["msg"] == "Client build info" {
			entries = append(entries, entry)
		}
	}
	return entries
}

func validHeader(authorization string) http.Header {
	return http.Header{
		"X-Client-Type":    {"prism"},
		"X-Client-Version": {"v1.13.0"},
		"Origin":           {"https://prismoverlay.com"},
		"Sec-Fetch-Site":   {"cross-site"},
		"Authorization":    {authorization},
		ClientBuildHeader:  {"eyJjIjoicHJpc20iLCJ2IjoidjEuMTMuMCIsIm9zIjoid2luZG93cyIsInNoYSI6ImFiYzEyMyIsInQiOjE3NjU5MDAwMDAsImsiOiJwcmlzbToxIn0.eep1jVsTY9HCBFQYK2457KcnkjkZquEh9Mvek3l4rDA"},
		ClientTimeHeader:   {"prism.1.1766000000.1-jiy0IUhftI3Tq3yJ2KgdUZEqjAuZz8tOjthAR5DC0"},
	}
}

func TestClientBuildMiddleware(t *testing.T) {
	t.Parallel()

	checker, err := clientbuild.NewChecker(
		[]string{"release AgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgI="},
		[]string{"prism 1 AQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQE="},
		func() time.Time { return time.Unix(1766000010, 0) },
	)
	require.NoError(t, err)

	validate := func(ctx context.Context, sessionID string) (domain.AuthSession, error) {
		if sessionID == "flsess_bad" {
			return domain.AuthSession{}, errors.New("bad session")
		}
		return domain.AuthSession{
			ID:           sessionID,
			IdentityType: domain.AuthSessionIdentityAnonymous,
			IdentityKey:  "user-xyz",
			ExpiresAt:    time.Now().Add(time.Hour),
		}, nil
	}
	bearer := NewBearerAuthMiddleware(validate, time.Now, BlocklistConfig{})

	run := func(t *testing.T, header http.Header) (map[string]any, int) {
		t.Helper()
		buf := &bytes.Buffer{}
		handler := ComposeMiddlewares(
			NewRequestLoggerMiddleware(slog.New(slog.NewJSONHandler(buf, nil))),
			NewClientBuildMiddleware(checker),
			bearer,
		)(func(w http.ResponseWriter, r *http.Request) {
			w.WriteHeader(http.StatusOK)
		})

		request := httptest.NewRequestWithContext(t.Context(), http.MethodGet, "/v1/playerdata", http.NoBody)
		request.Header = header
		w := httptest.NewRecorder()
		handler(w, request)

		entries := clientBuildLogEntries(t, buf)
		require.Len(t, entries, 1)
		return entries[0], w.Code
	}

	t.Run("valid", func(t *testing.T) {
		t.Parallel()
		entry, code := run(t, validHeader("Bearer flsess_abc"))
		require.Equal(t, http.StatusOK, code)
		require.Equal(t, "https://prismoverlay.com", entry["origin"])
		require.Equal(t, "cross-site", entry["secFetchSite"])

		build, ok := entry["clientBuild"].(map[string]any)
		require.True(t, ok)
		require.Equal(t, "valid", build["buildStatus"])
		require.Equal(t, "valid", build["timeStatus"])
		require.Equal(t, "windows", build["buildOs"])
		require.Equal(t, "release", build["buildKeyName"])
		require.InEpsilon(t, 100010.0, build["buildAge"], 0)
		require.InEpsilon(t, 10.0, build["diff"], 0)
		require.InEpsilon(t, 10.0, build["absDiff"], 0)
		require.Equal(t, true, build["keyMatches"])
		require.Equal(t, true, build["clientMatches"])
	})

	t.Run("logged when the bearer is rejected", func(t *testing.T) {
		t.Parallel()
		entry, code := run(t, validHeader("Bearer flsess_bad"))
		require.NotEqual(t, http.StatusOK, code)

		build, ok := entry["clientBuild"].(map[string]any)
		require.True(t, ok)
		require.Equal(t, "valid", build["buildStatus"])
		require.Equal(t, "valid", build["timeStatus"])
	})

	t.Run("missing", func(t *testing.T) {
		t.Parallel()
		entry, code := run(t, http.Header{})
		require.Equal(t, http.StatusOK, code)
		require.Empty(t, entry["origin"])
		require.Empty(t, entry["secFetchSite"])

		build, ok := entry["clientBuild"].(map[string]any)
		require.True(t, ok)
		require.Equal(t, "missing", build["buildStatus"])
		require.Equal(t, "missing", build["timeStatus"])
	})

	t.Run("an unconfigured checker still logs", func(t *testing.T) {
		t.Parallel()
		buf := &bytes.Buffer{}
		handler := ComposeMiddlewares(
			NewRequestLoggerMiddleware(slog.New(slog.NewJSONHandler(buf, nil))),
			NewClientBuildMiddleware(nil),
		)(func(w http.ResponseWriter, r *http.Request) {})
		handler(httptest.NewRecorder(), httptest.NewRequestWithContext(t.Context(), http.MethodGet, "/", http.NoBody))

		entries := clientBuildLogEntries(t, buf)
		require.Len(t, entries, 1)
		build, ok := entries[0]["clientBuild"].(map[string]any)
		require.True(t, ok)
		require.Equal(t, "unconfigured", build["buildStatus"])
	})
}
