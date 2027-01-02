local in_copyright = false

function RawBlock(el)
  if not FORMAT:match("latex") then
    return nil
  end

  if el.text:match('<section class="copyright">') then
    in_copyright = true
    return pandoc.RawBlock("latex", table.concat({
      "\\vspace*{\\fill}",
      "\\begingroup",
      "\\small",
      "\\setlength{\\parskip}{6pt}",
      "\\setlength{\\parindent}{0pt}",
    }, "\n"))
  end

  if in_copyright and el.text:match("</section>") then
    in_copyright = false
    return pandoc.RawBlock("latex", "\\endgroup\n\\clearpage")
  end

  return nil
end