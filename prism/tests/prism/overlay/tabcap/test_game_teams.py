from prism.overlay.tabcap.game_teams import GameTeams


def test_game_teams() -> None:
    teams = GameTeams()
    assert teams.for_game(None) == {}
    assert teams.for_game(1.0) == {}

    teams = teams.update(1.0, {"a": "red", "b": "blue"})
    assert teams.for_game(1.0) == {"a": "red", "b": "blue"}
    assert teams.for_game(2.0) == {}
    assert teams.for_game(None) == {}

    # Colors last the whole game: the newest read wins per player
    teams = teams.update(1.0, {"b": "green", "c": "aqua"})
    assert teams.for_game(1.0) == {"a": "red", "b": "green", "c": "aqua"}

    # A failed read keeps the old colors
    teams = teams.update(1.0, {})
    assert teams.for_game(1.0) == {"a": "red", "b": "green", "c": "aqua"}

    # A new game starts empty
    teams = teams.update(2.0, {"d": "pink"})
    assert teams.for_game(2.0) == {"d": "pink"}
    assert teams.for_game(1.0) == {}

    # Outside a game
    teams = teams.update(None, {"e": "white"})
    assert teams.for_game(None) == {"e": "white"}


def test_game_teams_is_immutable() -> None:
    teams = GameTeams().update(1.0, {"a": "red"})
    new = teams.update(1.0, {"a": "blue"})
    assert teams.for_game(1.0) == {"a": "red"}
    assert new.for_game(1.0) == {"a": "blue"}
