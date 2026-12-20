package ports

import (
	"fmt"
	"log/slog"
	"net/http"

	"github.com/Amund211/prism/flashlight/internal/clientbuild"
	"github.com/Amund211/prism/flashlight/internal/logging"
)

// Optional, experimental headers. Logged only.
const (
	ClientBuildHeader = "X-Client-Build"
	ClientTimeHeader  = "X-Client-Time"
)

// NewClientBuildMiddleware logs the optional client build info. It never
// rejects a request.
func NewClientBuildMiddleware(checker *clientbuild.Checker) func(http.HandlerFunc) http.HandlerFunc {
	return func(next http.HandlerFunc) http.HandlerFunc {
		return func(w http.ResponseWriter, r *http.Request) {
			ctx := r.Context()
			client := GetClient(r)
			result := checker.Check(
				r.Header.Get(ClientBuildHeader),
				r.Header.Get(ClientTimeHeader),
				client.RawType,
				client.RawVersion,
			)

			logging.FromContext(ctx).InfoContext(ctx, "Client build info",
				slog.String("origin", fmt.Sprintf("%.100s", r.Header.Get("Origin"))),
				slog.String("secFetchSite", fmt.Sprintf("%.50s", r.Header.Get("Sec-Fetch-Site"))),
				slog.Group("clientBuild",
					slog.String("buildStatus", string(result.BuildStatus)),
					slog.String("buildClient", result.BuildClient),
					slog.String("buildVersion", result.BuildVersion),
					slog.String("buildOs", result.BuildOS),
					slog.String("buildSha", result.BuildSHA),
					slog.Int64("buildTime", result.BuildTime),
					slog.Int64("buildAge", result.BuildAge),
					slog.String("buildKey", result.BuildKey),
					slog.String("buildKeyName", result.BuildKeyName),
					slog.String("timeStatus", string(result.TimeStatus)),
					slog.String("timeKeyClient", result.TimeKeyClient),
					slog.String("timeKeyVersion", result.TimeKeyVersion),
					slog.Int64("signedTime", result.SignedTime),
					slog.Int64("diff", result.Diff),
					slog.Int64("absDiff", result.AbsDiff),
					slog.Bool("keyMatches", result.KeyMatches),
					slog.Bool("clientMatches", result.ClientMatches),
				),
			)

			next(w, r)
		}
	}
}
