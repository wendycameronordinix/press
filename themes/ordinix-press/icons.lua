-- themes/ordinix-press/icons.lua
local script_dir = PANDOC_SCRIPT_FILE:match("^(.*[/\\])") or "./"
local icons_dir = script_dir .. "icons/"

local ICON_MAP = {
  ["✅"] = "tick.png",
  ["✔"] = "tick.png",
  ["☑"] = "tick.png",
  ["❌"] = "cross.png",
  ["✘"] = "cross.png",
  ["✖"] = "cross.png",
  ["⚠"] = "warning.png",
  ["🔑"] = "key.png",
  ["🗝"] = "key.png",
  ["📝"] = "note.png",
  ["🗒"] = "note.png",
  ["📋"] = "note.png",
  ["📌"] = "note.png",
  ["📎"] = "paperclip.png",
  ["🖇"] = "paperclip.png",
  ["🚀"] = "rocket.png",
  ["🎯"] = "target.png",
}

local function strip_variation_selectors(str)
  return str:gsub("\239\184\143", "")
end

local function split_icons(text)
  local earliest_pos = nil
  local matched_emoji = nil
  local matched_file = nil

  for emoji, filename in pairs(ICON_MAP) do
    local s = text:find(emoji, 1, true)
    if s and (not earliest_pos or s < earliest_pos) then
      earliest_pos = s
      matched_emoji = emoji
      matched_file = filename
    end
  end

  if not earliest_pos then
    return { pandoc.Str(text) }
  end

  local out = pandoc.List()
  local prefix = text:sub(1, earliest_pos - 1)
  if prefix ~= "" then
    out:insert(pandoc.Str(prefix))
  end

  local icon_path = icons_dir .. matched_file
  out:insert(pandoc.Image({ pandoc.Str("") }, icon_path, "", { height = "0.9em" }))

  local rest = text:sub(earliest_pos + #matched_emoji)
  if rest ~= "" then
    out:extend(split_icons(rest))
  end

  return out
end

function Str(el)
  local cleaned = strip_variation_selectors(el.text)
  local parts = split_icons(cleaned)
  if #parts == 1 and parts[1].t == "Str" and parts[1].text == el.text then
    return nil
  end
  return parts
end
