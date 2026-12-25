-- HRB Kaitun Draco | compact binary loader
local u="https://raw.githubusercontent.com/Chiuluonrb1/kaitun-draco/main/hrb_payload.bin.lua?v=20261226_build_283_level_switch_fix_01"
local ok,b=pcall(function() return game:HttpGet(u) end)
if not ok or type(b)~="string" then error("[HRB] Download failed") end
b=b:gsub("%s+","")
if #b==0 or #b%8~=0 or b:find("[^01]") then error("[HRB] Invalid binary") end
local t={}
for i=1,#b,8 do
 local n=tonumber(b:sub(i,i+7),2)
 if not n then error("[HRB] Decode failed") end
 t[#t+1]=string.char(n)
end
local f,e=loadstring(table.concat(t))
if not f then error("[HRB] Compile failed: "..tostring(e)) end
return f()
