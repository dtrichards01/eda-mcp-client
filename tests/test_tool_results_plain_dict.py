"""tool_results.to_plain_dict helpers."""
import pytest

from eda_mcp_client.web.tool_results import to_plain_dict


def test_to_plain_dict_passthrough():
    assert to_plain_dict({"a": 1}) == {"a": 1}


def test_to_plain_dict_model_dump():
  class Model:
      def model_dump(self):
          return {"x": 2}

  assert to_plain_dict(Model()) == {"x": 2}


def test_to_plain_dict_rejects_non_mapping():
    with pytest.raises(TypeError):
        to_plain_dict("nope")
