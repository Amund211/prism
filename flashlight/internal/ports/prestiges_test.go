package ports_test

import (
	"context"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"os"
	"testing"
	"time"

	"github.com/stretchr/testify/require"

	"github.com/Amund211/prism/flashlight/internal/app"
	"github.com/Amund211/prism/flashlight/internal/domain"
	"github.com/Amund211/prism/flashlight/internal/domaintest"
	"github.com/Amund211/prism/flashlight/internal/ports"
	"github.com/Amund211/prism/flashlight/internal/strutils"
)

func TestGetPrestigesHandler(t *testing.T) {
	t.Parallel()

	logger := slog.New(slog.NewTextHandler(os.Stderr, nil))
	sentryMiddleware := func(next http.HandlerFunc) http.HandlerFunc { return next }
	allowedOrigins, err := ports.NewDomainSuffixes("example.com", "test.com")
	require.NoError(t, err)

	makeFindMilestoneAchievements := func(expectedUUID string, achievements []domain.MilestoneAchievement, err error) app.FindMilestoneAchievements {
		return func(ctx context.Context, playerUUID string, gamemode domain.Gamemode, stat domain.Stat, milestones []int64) ([]domain.MilestoneAchievement, error) {
			require.Equal(t, domain.GamemodeOverall, gamemode)
			require.Equal(t, domain.StatStars, stat)

			require.Len(t, milestones, 100)
			for i, milestone := range milestones {
				expected := int64((i + 1) * 100)
				require.Equal(t, expected, milestone)
			}

			return achievements, err
		}
	}

	makeAssertNotCalled := func(t *testing.T) app.FindMilestoneAchievements {
		return func(ctx context.Context, playerUUID string, gamemode domain.Gamemode, stat domain.Stat, milestones []int64) ([]domain.MilestoneAchievement, error) {
			t.Helper()
			require.False(t, true, "FindMilestoneAchievements should not have been called")
			return nil, nil
		}
	}

	makeRequest := func(uuid string) *http.Request {
		req := httptest.NewRequestWithContext(t.Context(), "GET", "/v1/prestiges/"+uuid, nil)
		req.SetPathValue("uuid", uuid)
		return req
	}

	t.Run("Successful request", func(t *testing.T) {
		t.Parallel()

		rawPlayerUUID := "550e8400e29b41d4a716446655440000"
		playerUUID, err := strutils.NormalizeUUID(rawPlayerUUID)
		require.NoError(t, err)

		findMilestoneAchievements := makeFindMilestoneAchievements(
			playerUUID,
			[]domain.MilestoneAchievement{
				{
					Milestone: 100,
					After: &domain.MilestoneAchievementStats{
						Player: domaintest.NewPlayerBuilder(playerUUID).WithExperience(487_550).Build(time.Date(2021, 1, 1, 12, 0, 0, 0, time.UTC)),
						Value:  101,
					},
				},
			},
			nil,
		)

		stubRegisterUserVisit := func(ctx context.Context, userID string, ipHash string, userAgent string) (domain.User, error) {
			return domain.User{}, nil
		}

		handler, stop := ports.MakeGetPrestigesHandler(findMilestoneAchievements, stubRegisterUserVisit, allowedOrigins, logger, sentryMiddleware, sentryMiddleware, emptyBlocklistConfig)
		t.Cleanup(stop)

		req := makeRequest(rawPlayerUUID)
		w := httptest.NewRecorder()

		handler(w, req)

		require.Equal(t, http.StatusOK, w.Code)
		require.Equal(t, "application/json", w.Header().Get("Content-Type"))

		require.JSONEq(t, `
		{
			"success": true,
			"uuid": "550e8400-e29b-41d4-a716-446655440000",
			"prestiges": [
				{
					"stars": 100,
					"first_seen": {
						"experience": 487550,
						"queried_at": "2021-01-01T12:00:00Z",
						"stars": 101
					}
				}
			]
		}`, w.Body.String())
	})

	t.Run("Invalid UUID", func(t *testing.T) {
		t.Parallel()

		stubRegisterUserVisit := func(ctx context.Context, userID string, ipHash string, userAgent string) (domain.User, error) {
			return domain.User{}, nil
		}

		handler, stop := ports.MakeGetPrestigesHandler(makeAssertNotCalled(t), stubRegisterUserVisit, allowedOrigins, logger, sentryMiddleware, sentryMiddleware, emptyBlocklistConfig)
		t.Cleanup(stop)

		req := makeRequest("invalid-uuid")
		w := httptest.NewRecorder()

		handler(w, req)

		require.Equal(t, http.StatusBadRequest, w.Code)
		require.Equal(t, "application/json", w.Header().Get("Content-Type"))
		require.JSONEq(t, `{"success":false,"cause":"Invalid UUID"}`, w.Body.String())
	})

	t.Run("Missing UUID", func(t *testing.T) {
		t.Parallel()

		stubRegisterUserVisit := func(ctx context.Context, userID string, ipHash string, userAgent string) (domain.User, error) {
			return domain.User{}, nil
		}

		handler, stop := ports.MakeGetPrestigesHandler(makeAssertNotCalled(t), stubRegisterUserVisit, allowedOrigins, logger, sentryMiddleware, sentryMiddleware, emptyBlocklistConfig)
		t.Cleanup(stop)

		req := httptest.NewRequestWithContext(t.Context(), "GET", "/v1/prestiges", nil)
		w := httptest.NewRecorder()

		handler(w, req)

		require.Equal(t, http.StatusBadRequest, w.Code)
		require.Equal(t, "application/json", w.Header().Get("Content-Type"))
		require.JSONEq(t, `{"success":false,"cause":"Invalid UUID"}`, w.Body.String())
	})
}
