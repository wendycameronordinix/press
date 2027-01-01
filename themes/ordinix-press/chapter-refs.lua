-- themes/ordinix-press/chapter-refs.lua
local function run_citeproc(doc)
  if pandoc.utils and pandoc.utils.citeproc then
    return pandoc.utils.citeproc(doc)
  end
  return pandoc.utils.run_json_filter(
    doc,
    "pandoc",
    { "--from=json", "--to=json", "--citeproc" }
  )
end

local function extract_refs_div(blocks)
  for i, el in ipairs(blocks) do
    if el.t == "Div" and el.identifier == "refs" then
      table.remove(blocks, i)
      el.identifier = "" -- Prevent duplicate #refs IDs across chapters
      for _, entry in ipairs(el.content) do
        if entry.t == "Div" and entry.attributes then
          entry.attributes["role"] = nil -- Avoid deprecated doc-biblioentry in EPUB 3.4
        end
      end
      return el
    end
  end
  return nil
end

local function get_initial_letter(entry)
  local txt = ""
  if pandoc.utils and pandoc.utils.stringify then
    txt = pandoc.utils.stringify(entry) or ""
  end
  local letter = txt:match("%a")
  if letter then
    return string.upper(letter)
  end
  return "#"
end

local function append_alphabetical_bibliography(blocks, master_refs)
  if not master_refs or #master_refs.content == 0 then
    return
  end

  local bib_title = os.getenv("ORDINIX_BIB_TITLE")
  if not bib_title or bib_title == "" then
    bib_title = "Appendix 1: Bibliography"
  end

  blocks:insert(
    pandoc.RawBlock("latex", "\\addtocontents{toc}{\\protect\\setcounter{tocdepth}{0}}")
  )
  blocks:insert(
    pandoc.Header(1, { pandoc.Str(bib_title) }, pandoc.Attr("", { "unnumbered" }))
  )

  local current_letter = nil
  local bucket = pandoc.List()

  local function flush_bucket()
    if #bucket == 0 then
      return
    end
    blocks:insert(pandoc.Div(bucket, pandoc.Attr("", master_refs.classes, master_refs.attributes)))
    bucket = pandoc.List()
  end

  for _, entry in ipairs(master_refs.content) do
    local letter = get_initial_letter(entry)
    if letter ~= current_letter then
      flush_bucket()
      current_letter = letter
      if FORMAT:match("latex") then
        blocks:insert(pandoc.RawBlock("latex", "\\subsection*{" .. letter .. "}"))
      else
        blocks:insert(
          pandoc.Div({ pandoc.Para({ pandoc.Str(letter) }) }, pandoc.Attr("", { "bib-letter" }))
        )
      end
    end
    bucket:insert(entry)
  end

  flush_bucket()
end

function Pandoc(doc)
  if doc.meta["link-citations"] == nil then
    doc.meta["link-citations"] = true
  end

  -- 1. Build master bibliography across the entire book
  local full_doc = run_citeproc(doc)
  local master_refs = extract_refs_div(full_doc.blocks)

  -- 2. Split blocks by top-level chapter (H1) and build per-chapter references
  local new_blocks = pandoc.List()
  local current_chapter = pandoc.List()
  local in_chapter = false

  local function flush_chapter()
    if #current_chapter == 0 then
      return
    end
    if in_chapter then
      local chap_doc = run_citeproc(pandoc.Pandoc(current_chapter, doc.meta))
      local chap_refs = extract_refs_div(chap_doc.blocks)
      new_blocks:extend(chap_doc.blocks)
      if chap_refs and #chap_refs.content > 0 then
        new_blocks:insert(
          pandoc.Header(2, { pandoc.Str("References") }, pandoc.Attr("", { "unnumbered" }))
        )
        new_blocks:insert(chap_refs)
      end
    else
      new_blocks:extend(current_chapter)
    end
    current_chapter = pandoc.List()
  end

  for _, block in ipairs(doc.blocks) do
    if block.t == "Header" and block.level == 1 then
      flush_chapter()
      in_chapter = true
    end
    current_chapter:insert(block)
  end
  flush_chapter()

  -- 3. Append the alphabetical master bibliography at the end of the book
  append_alphabetical_bibliography(new_blocks, master_refs)

  return pandoc.Pandoc(new_blocks, full_doc.meta)
end
