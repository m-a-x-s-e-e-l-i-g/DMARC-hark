import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.parser import parse_dmarc_xml

SAMPLE_XML = b"""<?xml version="1.0" encoding="UTF-8" ?>
<feedback>
  <report_metadata>
    <org_name>Google Inc.</org_name>
    <email>noreply-dmarc-support@google.com</email>
    <extra_contact_info>https://support.google.com/a/answer/2466580</extra_contact_info>
    <report_id>12345678901234567890</report_id>
    <date_range>
      <begin>1700000000</begin>
      <end>1700086399</end>
    </date_range>
  </report_metadata>
  <policy_published>
    <domain>example.com</domain>
    <adkim>r</adkim>
    <aspf>r</aspf>
    <p>none</p>
    <sp>none</sp>
    <pct>100</pct>
  </policy_published>
  <record>
    <row>
      <source_ip>203.0.113.1</source_ip>
      <count>5</count>
      <policy_evaluated>
        <disposition>none</disposition>
        <dkim>pass</dkim>
        <spf>pass</spf>
      </policy_evaluated>
    </row>
    <identifiers>
      <header_from>example.com</header_from>
      <envelope_from>bounce.example.com</envelope_from>
      <envelope_to>inbox@example.net</envelope_to>
    </identifiers>
    <auth_results>
      <dkim>
        <domain>example.com</domain>
        <result>pass</result>
        <selector>default</selector>
      </dkim>
      <spf>
        <domain>example.com</domain>
        <result>pass</result>
      </spf>
    </auth_results>
  </record>
  <record>
    <row>
      <source_ip>198.51.100.42</source_ip>
      <count>3</count>
      <policy_evaluated>
        <disposition>quarantine</disposition>
        <dkim>fail</dkim>
        <spf>fail</spf>
        <reason>
          <type>forwarded</type>
          <comment>Seen through a forwarding service</comment>
        </reason>
      </policy_evaluated>
    </row>
    <identifiers>
      <header_from>example.com</header_from>
      <envelope_from>mail.example.net</envelope_from>
    </identifiers>
    <auth_results>
      <dkim>
        <domain>mail.example.net</domain>
        <result>fail</result>
        <selector>default</selector>
      </dkim>
      <spf>
        <domain>mail.example.net</domain>
        <result>fail</result>
      </spf>
    </auth_results>
  </record>
</feedback>
"""


def test_parse_returns_three_top_level_keys():
    result = parse_dmarc_xml(SAMPLE_XML)
    assert "report_metadata" in result
    assert "policy_published" in result
    assert "records" in result


def test_parse_report_metadata():
    result = parse_dmarc_xml(SAMPLE_XML)
    meta = result["report_metadata"]
    assert meta["org_name"] == "Google Inc."
    assert meta["email"] == "noreply-dmarc-support@google.com"
    assert meta["report_id"] == "12345678901234567890"
    assert meta["date_begin"] == 1700000000
    assert meta["date_end"] == 1700086399


def test_parse_policy_published():
    result = parse_dmarc_xml(SAMPLE_XML)
    pol = result["policy_published"]
    assert pol["domain"] == "example.com"
    assert pol["adkim"] == "r"
    assert pol["aspf"] == "r"
    assert pol["p"] == "none"
    assert pol["pct"] == 100


def test_parse_records_count():
    result = parse_dmarc_xml(SAMPLE_XML)
    assert len(result["records"]) == 2


def test_parse_passing_record():
    result = parse_dmarc_xml(SAMPLE_XML)
    rec = result["records"][0]
    assert rec["source_ip"] == "203.0.113.1"
    assert rec["count"] == 5
    assert rec["disposition"] == "none"
    assert rec["dkim_result"] == "pass"
    assert rec["spf_result"] == "pass"
    assert rec["dkim_alignment"] == "pass"
    assert rec["spf_alignment"] == "pass"
    assert rec["header_from"] == "example.com"
    assert rec["dkim_domain"] == "example.com"
    assert rec["dkim_selector"] == "default"
    assert rec["spf_domain"] == "example.com"
    assert rec["envelope_from"] == "bounce.example.com"
    assert rec["envelope_to"] == "inbox@example.net"


def test_parse_failing_record():
    result = parse_dmarc_xml(SAMPLE_XML)
    rec = result["records"][1]
    assert rec["source_ip"] == "198.51.100.42"
    assert rec["count"] == 3
    assert rec["disposition"] == "quarantine"
    assert rec["dkim_result"] == "fail"
    assert rec["spf_result"] == "fail"
    assert rec["dkim_alignment"] == "fail"
    assert rec["spf_alignment"] == "fail"
    assert rec["dkim_domain"] == "mail.example.net"
    assert rec["spf_domain"] == "mail.example.net"
    assert rec["override_reason_type"] == "forwarded"
    assert rec["override_reason_comment"] == "Seen through a forwarding service"


def test_parse_gzip_xml():
    import gzip
    compressed = gzip.compress(SAMPLE_XML)

    import io
    with gzip.open(io.BytesIO(compressed)) as f:
        xml_bytes = f.read()

    result = parse_dmarc_xml(xml_bytes)
    assert result["policy_published"]["domain"] == "example.com"


def test_parse_zip_xml():
    import io
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("report.xml", SAMPLE_XML)
    buf.seek(0)

    with zipfile.ZipFile(buf) as zf:
        xml_bytes = zf.read("report.xml")

    result = parse_dmarc_xml(xml_bytes)
    assert len(result["records"]) == 2


if __name__ == "__main__":
    tests = [
        test_parse_returns_three_top_level_keys,
        test_parse_report_metadata,
        test_parse_policy_published,
        test_parse_records_count,
        test_parse_passing_record,
        test_parse_failing_record,
        test_parse_gzip_xml,
        test_parse_zip_xml,
    ]

    passed = 0
    failed = 0
    for t in tests:
        try:
            t()
            print(f"  PASS  {t.__name__}")
            passed += 1
        except Exception as exc:
            print(f"  FAIL  {t.__name__}: {exc}")
            failed += 1

    print(f"\n{passed} passed, {failed} failed")
    sys.exit(0 if failed == 0 else 1)
