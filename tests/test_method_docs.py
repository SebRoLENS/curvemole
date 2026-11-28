from curvemole.core.method_docs import MethodDoc


def test_method_doc_renders_all_sections_and_tooltips():
    doc = MethodDoc("ALS", "Asymmetric least squares <baseline>.", good_for=["Raman"], avoid_when=["broad peaks"],
                    parameters={"lam": "Stiffness."}, typical_values={"lam": "1e5–1e7"}, references=["Eilers 2005"])
    html = doc.to_html()
    assert "&lt;baseline&gt;" in html and "Good for" in html and "Avoid when" in html and "1e5–1e7" in html
    assert doc.parameter_tooltip("lam") == "Stiffness.\nTypical: 1e5–1e7"
    assert doc.parameter_tooltip("missing") == ""
    markdown = doc.to_markdown()
    assert markdown.startswith("### ALS") and "- `lam`: Stiffness. (typical: 1e5–1e7)" in markdown
    assert "Bueno" in doc.to_html(labels={"good_for": "Bueno"})
