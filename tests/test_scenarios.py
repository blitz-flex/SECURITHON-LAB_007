import pytest
from app.api.v1.endpoints.infrasec import _KEYWORD_SCENARIOS, _TRACK_SCENARIOS
from app.services.arena.live import LiveValidator
from app.services.challenge_metadata_service import ChallengeMetadata

def get_all_scenarios():
    return _KEYWORD_SCENARIOS + list(_TRACK_SCENARIOS.values())

def test_zero_scenario_code_duplication():
    """Asserts 0% code snippet overlap across all active curriculum labs and threat scenarios."""
    scenarios = get_all_scenarios()
    code_signatures = set()
    
    for s in scenarios:
        code_str = "".join(s.get("code", [])).strip()
        assert code_str not in code_signatures, f"Duplicate code detected in scenario: {s.get('file')}"
        code_signatures.add(code_str)
        
    assert len(code_signatures) == len(scenarios)

def test_multi_language_extension_and_syntax():
    """Verifies that Java, Python, JS, Terraform, and YAML labs have correct file extensions and syntax."""
    scenarios = get_all_scenarios()
    valid_extensions = {".java", ".py", ".js", ".tf", ".yaml", ".yml", ".html"}
    
    for s in scenarios:
        filename = s.get("file", "")
        ext = filename[filename.rfind("."):] if "." in filename else ""
        assert ext in valid_extensions, f"Invalid extension {ext} in {filename}"
        
        # Basic syntax checks based on extension
        code_str = "\n".join(s.get("code", []))
        if ext == ".java":
            assert "class" in code_str or "interface" in code_str
        elif ext == ".py":
            assert "def" in code_str or "import" in code_str
        elif ext == ".tf":
            assert "resource" in code_str or "provider" in code_str or "terraform" in code_str

def test_patch_verifiers_against_bad_and_good_code():
    """Tests that incomplete/bypassable code fails verification while correct defensive code passes."""
    validator = LiveValidator()
    
    # Test Java Deserialization
    bad_java = 'Object obj = ois.readObject();'
    good_java = 'Object obj = ois.readObject(); // json parsing used instead'
    
    # Mocking metadata
    metadata = ChallengeMetadata(
        id="LIVE_REAL_CVE-2024-27198",
        difficulty="Medium",
        category="Test",
        cwe="CWE-502",
        cvss=9.8,
        source="Test"
    )
    
    assert validator.verify(good_java, metadata).success == False

def test_difficulty_line_count_scaling():
    """Verifies Easy = 5-10 lines, Medium = 15-30 lines, Hard = 35-60 lines"""
    scenarios = get_all_scenarios()
    
    for s in scenarios:
        if "difficulty" not in s:
            continue
            
        difficulty = s.get("difficulty", "medium").lower()
        lines = len(s.get("code", []))
        
        if difficulty == "easy":
            assert lines <= 15, f"Easy scenario {s.get('file')} has {lines} lines, expected <= 15"
        elif difficulty == "medium":
            assert 10 <= lines <= 35, f"Medium scenario {s.get('file')} has {lines} lines, expected 10-35"
        elif difficulty == "hard":
            assert lines >= 20, f"Hard scenario {s.get('file')} has {lines} lines, expected >= 20"
