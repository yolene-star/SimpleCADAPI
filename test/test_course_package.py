"""Guard the same file mapping used by git archive, without a checkout dependency."""
import pytest
from tools.package_course import check_files


def test_reject_incomplete_archive():
    with pytest.raises(ValueError, match="Missing"):
        check_files({"REVISION.txt": b"a" * 40})


def test_private_workspace_rejected():
    with pytest.raises(ValueError, match="private"):
        check_files({"workspace/.sca-editor/chat.db": b""})
