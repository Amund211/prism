package ports

import (
	"context"
	"encoding/json/v2"
	"errors"
	"fmt"
	"log/slog"
	"net/http"

	"github.com/Amund211/prism/flashlight/internal/app"
	"github.com/Amund211/prism/flashlight/internal/domain"
	"github.com/Amund211/prism/flashlight/internal/logging"
	"github.com/Amund211/prism/flashlight/internal/reporting"
)

type accountResponse struct {
	Success  bool   `json:"success"`
	Username string `json:"username,omitzero"`
	UUID     string `json:"uuid,omitzero"`
	Cause    string `json:"cause,omitzero"`
}

func MakeGetAccountByUsernameHandler(
	getAccountByUsername app.GetAccountByUsername,
	registerUserVisit app.RegisterUserVisit,
	allowedOrigins *DomainSuffixes,
	rootLogger *slog.Logger,
	sentryMiddleware func(http.HandlerFunc) http.HandlerFunc,
	clientBuildMiddleware func(http.HandlerFunc) http.HandlerFunc,
	bearerAuthMiddleware func(http.HandlerFunc) http.HandlerFunc,
	blocklistConfig BlocklistConfig,
) (http.HandlerFunc, func()) {
	rateLimit, stop := NewAuthRateLimitMiddleware(PrismRateLimitPolicy, jsonRateLimitExceeded)

	middleware := ComposeMiddlewares(
		NewRequestLoggerMiddleware(rootLogger),
		sentryMiddleware,
		clientBuildMiddleware,
		BuildBlocklistMiddleware(blocklistConfig),
		buildMetricsMiddleware("get_account_by_username"),
		NewReportingMetaMiddleware("get_account_by_username"),
		BuildCORSMiddleware(allowedOrigins),
		bearerAuthMiddleware,
		rateLimit,
		BuildRegisterUserVisitMiddleware(registerUserVisit),
	)

	handler := func(w http.ResponseWriter, r *http.Request) {
		ctx := r.Context()
		username := r.PathValue("username")

		logging.FromContext(ctx).InfoContext(ctx, "Handling get_account_by_username request",
			slog.String("username", username),
		)

		handleError := func(ctx context.Context, cause string, statusCode int) {
			response, err := makeErrorAccountResponse(ctx, cause)
			if err != nil {
				reporting.Report(ctx, fmt.Errorf("failed to marshal error response: %w", err))
				w.Header().Set("Content-Type", "application/json")
				w.WriteHeader(http.StatusInternalServerError)
				w.Write([]byte(`{"success":false,"cause":"internal server error"}`))
				return
			}

			w.Header().Set("Content-Type", "application/json")
			w.WriteHeader(statusCode)
			w.Write(response)
		}

		ctx = logging.AddMetaToContext(ctx,
			slog.String("username", username),
		)
		ctx = reporting.AddExtrasToContext(ctx,
			map[string]string{
				"username": username,
			},
		)

		usernameLength := len(username)
		if usernameLength == 0 || usernameLength > 100 {
			handleError(ctx, "invalid username length", http.StatusBadRequest)
			return
		}

		if !domain.IsValidUsername(username) {
			logging.FromContext(ctx).WarnContext(ctx, "Rejecting invalid username")
			handleError(ctx, "invalid username", http.StatusBadRequest)
			return
		}

		account, err := getAccountByUsername(ctx, username)
		if errors.Is(err, domain.ErrUsernameNotFound) {
			handleError(ctx, "not found", http.StatusNotFound)
			return
		} else if errors.Is(err, domain.ErrInvalidUsername) {
			handleError(ctx, "invalid username", http.StatusBadRequest)
			return
		} else if errors.Is(err, domain.ErrTemporarilyUnavailable) {
			handleError(ctx, "temporarily unavailable", http.StatusServiceUnavailable)
			return
		}

		if err != nil {
			// NOTE: GetAccountByUsername implementations handle their own error reporting
			handleError(ctx, "internal server error", http.StatusInternalServerError)
			return
		}

		ctx = reporting.AddExtrasToContext(ctx,
			map[string]string{
				"uuid": account.UUID,
			},
		)
		ctx = logging.AddMetaToContext(ctx, slog.String("uuid", account.UUID))

		response, err := makeSuccessAccountResponse(ctx, account)
		if err != nil {
			reporting.Report(ctx, fmt.Errorf("failed to create success response: %w", err))
			handleError(ctx, "internal server error", http.StatusInternalServerError)
			return
		}

		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(http.StatusOK)
		w.Write(response)
	}

	return middleware(handler), stop
}

func makeAccountResponse(ctx context.Context, username string, success bool, uuid string, cause string) ([]byte, error) {
	resp := accountResponse{
		Success:  success,
		Username: username,
		UUID:     uuid,
		Cause:    cause,
	}
	data, err := json.Marshal(resp)
	if err != nil {
		return nil, fmt.Errorf("failed to marshal response: %w", err)
	}
	return data, nil
}

func makeSuccessAccountResponse(ctx context.Context, account domain.Account) ([]byte, error) {
	return makeAccountResponse(ctx, account.Username, true, account.UUID, "")
}

// The response does not echo the requested username or uuid: it can be
// invalid UTF-8, which the JSON encoder rejects.
func makeErrorAccountResponse(ctx context.Context, cause string) ([]byte, error) {
	return makeAccountResponse(ctx, "", false, "", cause)
}
