import fedwatch as fw
import generate_report as gr


def test_contract_symbol():
    assert fw.contract_symbol(2027, 1) == "ZQF27.CBT"
    assert fw.contract_symbol(2026, 12) == "ZQZ26.CBT"


def test_implied_path_hand_example():
    # Jan meeting day 20 of 31 (not in the last 7 days): uses the Jan contract.
    path = fw.implied_path(["2027-01-20"], {"ZQF27.CBT": 96.10}, 3.88, "2026-12-24")
    expected = (3.90 - 3.88 * 20 / 31) / (11 / 31)
    assert len(path) == 1 and round(path[0]["expected_rate"], 4) == round(expected, 4)


def test_implied_path_late_month_uses_next_contract():
    path = fw.implied_path(["2027-01-27", "2027-03-17"],
                           {"ZQG27.CBT": 95.65, "ZQH27.CBT": 95.56}, 4.14, "2026-12-24")
    assert round(path[0]["expected_rate"], 4) == 4.35
    r1 = (4.44 - 4.35 * 17 / 31) / (14 / 31)
    assert round(path[1]["expected_rate"], 4) == round(r1, 4)


def test_distribution_split():
    assert fw.distribution(3.82, 3.875) == {"Hold": 78, "25 bp cut": 22}


def test_distribution_two_steps():
    assert fw.distribution(3.30, 3.875) == {"≥50 bp cut": 100}


def test_fedwatch_missing_contract():
    assert fw.implied_path(["2027-03-17"], {}, 4.14, "2026-12-24") == []
    lines = gr.fed_odds_section([])
    assert "| — | Not available for this date | — |" in lines


def test_fed_odds_section_rows():
    lines = gr.fed_odds_section([{"meeting": "2027-01-27", "expected_rate": 4.35,
                                  "odds": {"25 bp hike": 84, "Hold": 16}}])
    assert lines[0] == "## Fed Watch — Market-Implied Odds"
    assert "| Jan 27 | 4.35% | 25 bp hike 84% · Hold 16% |" in lines
    assert any("Not CME FedWatch data" in l for l in lines)
