-- HRB Kaitun Draco | binary payload loader
local URL = "https://raw.githubusercontent.com/Chiuluonrb1/kaitun-draco/main/hrb_payload.bin.lua"
local ok, data = pcall(function()
    return game:HttpGet(URL)
end)
if not ok or type(data) ~= "string" then
    error("[HRB] Cannot download binary payload")
end
data = data:gsub("%s+", "")
if #data == 0 or (#data % 8) ~= 0 or data:find("[^01]") then
    error("[HRB] Invalid binary payload")
end
local out = {}
for i = 1, #data, 8 do
    local byte = tonumber(data:sub(i, i + 7), 2)
    if not byte then error("[HRB] Binary decode failed") end
    out[#out + 1] = string.char(byte)
end
local source = table.concat(out)
local fn, err = loadstring(source)
if not fn then error("[HRB] Lua compile error: " .. tostring(err)) end
return fn()
