-- ============================================================================
-- HRB | CHỊU LUÔN RB - KAITUN DRACO (BẢN ĐỌC DỮ LIỆU ĐA NGUỒN & CHỐNG KẸT)
-- Bám dữ liệu thực tế (Live State-Driven) + Staged Loader + StepToken Mutex
-- ============================================================================

if not game:IsLoaded() then
    game.Loaded:Wait()
end
task.wait(0.8)

local Players = game:GetService("Players")
local TweenService = game:GetService("TweenService")
local UserInputService = game:GetService("UserInputService")
local ReplicatedStorage = game:GetService("ReplicatedStorage")

local LocalPlayer = Players.LocalPlayer or Players.PlayerAdded:Wait()

local function resolveGuiParent()
    local pgui = LocalPlayer:FindFirstChildOfClass("PlayerGui") or LocalPlayer:WaitForChild("PlayerGui", 15)
    if pgui then
        return pgui
    end
    local huiFn = (getgenv and getgenv().gethui) or gethui or get_hidden_gui
    if type(huiFn) == "function" then
        local ok, hiddenGui = pcall(huiFn)
        if ok and hiddenGui then
            return hiddenGui
        end
    end
    return nil
end

local PlayerGui = resolveGuiParent()

-- ----------------------------------------------------------------------------
-- CẤU HÌNH CHUNG & THÔNG SỐ ĐỘ CAO / NHỊP ĐÁNH
-- ----------------------------------------------------------------------------
local Config = {
    Title = "Chịu Luôn RB - KAITUN DRACO",
    MainHeader = "HRB | Chịu Luôn RB - KAITUN DRACO",
    GetKeyLink = "https://link-get-key-cua-ban.example/kaitun-draco",
    ValidKeys = {
        ["DRACO-VIP-2026"] = true,
        ["KAITUN-HRB-FREE"] = true,
        ["CHIU-LUON-RB"] = true,
    },
    AllowAnyNonEmptyKey = true,
    CherryBlossomBgAssetId = "rbxassetid://0",
    MaxFruitValueForRaid = 1000000,
    Presets = {
        Option1 = { Name = "1v 2d 1x", Yellow = 1, Red = 2, Blue = 1 },
        Option2 = { Name = "1v 2x 1d", Yellow = 1, Blue = 2, Red = 1 },
    },
    Combat = {
        HoverHeightMelee = 18,
        HoverHeightGun = 26,
        MaxPullDistance = 160,
        SafeAttackDist = 18,
        SweepRequiresSea = 3,
        GunFireDelay = 0.14,
    },
    SeaPlaceIds = {
        [2753915549] = 1,
        [4442272183] = 2,
        [7449423635] = 3,
    },
    DragonTalonFullMastery = 350,
    TalonPopupCooldown = 300, -- Chống bật lặp lại sau khi bấm "Biết rồi"
    PortTownTargets = { "Pirate Millionaire", "Pistol Billionaire" },
    HauntedCastleTargets = { "Reborn Skeleton", "Living Zombie", "Demonic Soul", "Possessed Mummy" },
    SeaEventTargets = { "Shark", "Piranha", "Ship Raid", "Terrorshark", "Rumbling Waters" },
    EliteTargets = { "Deandre", "Diablo", "Urban" },
}

-- ----------------------------------------------------------------------------
-- TRẠNG THÁI VẬN HÀNH & KHÓA ĐỘC QUYỀN (StepToken)
-- ----------------------------------------------------------------------------
local RuntimeState = {
    IsUnlocked = false,
    KaitunEnabled = true,       -- Mặc định BẬT khi get key xong
    SelectedOption = 0,         -- 0 = Tắt cả 2 hướng mặc định; 1 hoặc 2 khi người dùng bấm chọn
    CurrentTask = "Đang khởi động...",
    LoopDelay = 0.85,

    StepToken = 0,
    ActiveStepName = "IDLE",
    ManualControlLocked = false,
    ActiveBlockingPrompt = nil,

    -- Chống spam popup Võ Rồng sau khi bấm "Biết rồi"
    TalonPromptDismissed = false,
    TalonPromptDismissedAt = 0,
    TalonPromptSessionKey = "",
    UsingNonDragonMelee = false,

    -- Dữ liệu đọc từ game (Live State)
    SeaId = 0,
    Level = 0,
    Beli = 0,
    Fragments = 0,
    HasPortalAccess = true,
    HasDragonTalon = false,
    DragonTalonMastery = 0,
    HasDragonTalonFullZXC = false,
    TalonProbeSource = "NONE",

    BeltCount = 0,
    BeltColor = "Chưa có",
    NeedsFruitTradeBelt = false,
    NeedsRandomDropBelt = false,
    NeedsEliteCount = 0,
    HasVolcanicMagnet = false,
    HasVolcanoIsland = false,
    DragonheartMastery = 0,
    DragonstormMastery = 0,
    HallowScytheMastery = 0,
    DracoRaceTier = 0,
    HasHydraHeartPull = false,
    V4TorchCompleted = false,
    SweepEnabled = false,
    ActiveLavaBackup = {},
}

for _, name in ipairs({ "HRB_Gateway_UI", "HRB_KaitunDraco_MainUI", "HRB_BlockingPrompt_UI" }) do
    local oldGui = PlayerGui and PlayerGui:FindFirstChild(name)
    if oldGui then
        oldGui:Destroy()
    end
end

-- ----------------------------------------------------------------------------
-- TIỆN ÍCH UI & POPUP KHÓA CHỮ XANH LÁ ("BIẾT RỒI")
-- ----------------------------------------------------------------------------
local function addCorner(instance, radius)
    local c = Instance.new("UICorner")
    c.CornerRadius = UDim.new(0, radius)
    c.Parent = instance
    return c
end

local function addStroke(instance, color, thickness, transparency)
    local s = Instance.new("UIStroke")
    s.Color = color
    s.Thickness = thickness or 1.5
    s.Transparency = transparency or 0
    s.Parent = instance
    return s
end

local function makeDraggable(frame, dragHandle)
    local handle = dragHandle or frame
    local dragging = false
    local dragInput, dragStart, startPos

    handle.InputBegan:Connect(function(input)
        if input.UserInputType == Enum.UserInputType.MouseButton1 or input.UserInputType == Enum.UserInputType.Touch then
            dragging = true
            dragStart = input.Position
            startPos = frame.Position
            input.Changed:Connect(function()
                if input.UserInputState == Enum.UserInputState.End then
                    dragging = false
                end
            end)
        end
    end)

    handle.InputChanged:Connect(function(input)
        if input.UserInputType == Enum.UserInputType.MouseMovement or input.UserInputType == Enum.UserInputType.Touch then
            dragInput = input
        end
    end)

    UserInputService.InputChanged:Connect(function(input)
        if input == dragInput and dragging then
            local delta = input.Position - dragStart
            frame.Position = UDim2.new(
                startPos.X.Scale,
                startPos.X.Offset + delta.X,
                startPos.Y.Scale,
                startPos.Y.Offset + delta.Y
            )
        end
    end)
end

local function showBlockingGreenPopup(titleText, messageText, onAcknowledge)
    if not PlayerGui then
        return
    end
    RuntimeState.ManualControlLocked = true

    if RuntimeState.ActiveBlockingPrompt then
        RuntimeState.ActiveBlockingPrompt:Destroy()
        RuntimeState.ActiveBlockingPrompt = nil
    end

    local gui = Instance.new("ScreenGui")
    gui.Name = "HRB_BlockingPrompt_UI"
    gui.ResetOnSpawn = false
    gui.IgnoreGuiInset = true
    gui.DisplayOrder = 10000
    gui.Parent = PlayerGui
    RuntimeState.ActiveBlockingPrompt = gui

    local box = Instance.new("Frame")
    box.Size = UDim2.new(0.78, 0, 0, 220)
    box.Position = UDim2.new(0.11, 0, 0.5, -110)
    box.BackgroundColor3 = Color3.fromRGB(16, 12, 26)
    box.BorderSizePixel = 0
    box.Parent = gui
    addCorner(box, 16)
    addStroke(box, Color3.fromRGB(34, 197, 94), 2, 0.1)

    local title = Instance.new("TextLabel")
    title.Size = UDim2.new(1, -24, 0, 32)
    title.Position = UDim2.new(0, 12, 0, 12)
    title.BackgroundTransparency = 1
    title.Font = Enum.Font.GothamBold
    title.TextSize = 16
    title.TextColor3 = Color3.fromRGB(74, 222, 128)
    title.Text = titleText
    title.Parent = box

    local body = Instance.new("TextLabel")
    body.Size = UDim2.new(1, -28, 0, 102)
    body.Position = UDim2.new(0, 14, 0, 48)
    body.BackgroundTransparency = 1
    body.TextWrapped = true
    body.Font = Enum.Font.GothamBold
    body.TextSize = 14
    body.TextColor3 = Color3.fromRGB(34, 197, 94)
    body.Text = messageText
    body.Parent = box

    local btn = Instance.new("TextButton")
    btn.Size = UDim2.new(0, 160, 0, 42)
    btn.Position = UDim2.new(0.5, -80, 1, -56)
    btn.BackgroundColor3 = Color3.fromRGB(34, 197, 94)
    btn.BorderSizePixel = 0
    btn.Font = Enum.Font.GothamBold
    btn.TextSize = 15
    btn.TextColor3 = Color3.fromRGB(10, 20, 12)
    btn.Text = "Biết rồi"
    btn.Parent = box
    addCorner(btn, 10)

    btn.MouseButton1Click:Connect(function()
        if RuntimeState.ActiveBlockingPrompt then
            RuntimeState.ActiveBlockingPrompt:Destroy()
            RuntimeState.ActiveBlockingPrompt = nil
        end
        RuntimeState.ManualControlLocked = false
        if onAcknowledge then
            onAcknowledge()
        end
    end)
end

-- ----------------------------------------------------------------------------
-- MODULE 1: ĐỌC DỮ LIỆU ĐA NGUỒN (ACC + SERVER + BACKPACK + UI/ATTRIBUTES)
-- ----------------------------------------------------------------------------
local StateReader = {}

local function safeInvokeCommF(args)
    local ok, res = pcall(function()
        local remotes = ReplicatedStorage:FindFirstChild("Remotes")
        local commF = remotes and remotes:FindFirstChild("CommF_")
        if commF then
            return commF:InvokeServer(table.unpack(args))
        end
        return nil
    end)
    if ok then
        return res
    end
    return nil
end

function StateReader.detectSea()
    local detected = Config.SeaPlaceIds[game.PlaceId]
    if not detected then
        local ok, isSea3 = pcall(function()
            return workspace:FindFirstChild("Map") and (
                workspace.Map:FindFirstChild("Tiki Outpost") ~= nil
                or workspace.Map:FindFirstChild("Hydra Island") ~= nil
                or workspace.Map:FindFirstChild("Haunted Castle") ~= nil
            )
        end)
        if ok and isSea3 then
            detected = 3
        end
    end
    RuntimeState.SeaId = detected or RuntimeState.SeaId
    return RuntimeState.SeaId
end

function StateReader.readPlayerData()
    local dataFolder = LocalPlayer:FindFirstChild("Data")
    if dataFolder then
        local lvl = dataFolder:FindFirstChild("Level")
        local beli = dataFolder:FindFirstChild("Beli")
        local frag = dataFolder:FindFirstChild("Fragments")
        local race = dataFolder:FindFirstChild("Race")
        if lvl then RuntimeState.Level = tonumber(lvl.Value) or 0 end
        if beli then RuntimeState.Beli = tonumber(beli.Value) or 0 end
        if frag then RuntimeState.Fragments = tonumber(frag.Value) or 0 end
        if race and type(race.Value) == "string" and string.find(string.lower(race.Value), "draco") then
            RuntimeState.DracoRaceTier = math.max(RuntimeState.DracoRaceTier, 1)
        end
    end
end

local function checkSkillsGuiUnlocked(toolNameLower)
    local pgui = LocalPlayer:FindFirstChildOfClass("PlayerGui")
    if not pgui then return false end
    local foundZ, foundX, foundC = false, false, false
    local ok = pcall(function()
        for _, desc in ipairs(pgui:GetDescendants()) do
            if desc:IsA("TextLabel") or desc:IsA("TextButton") then
                local txt = string.upper(tostring(desc.Text or ""))
                if txt == "Z" or string.find(txt, "^%[Z%]") then foundZ = true end
                if txt == "X" or string.find(txt, "^%[X%]") then foundX = true end
                if txt == "C" or string.find(txt, "^%[C%]") then foundC = true end
            end
        end
    end)
    if ok and foundZ and foundX and foundC and string.find(toolNameLower, "dragon talon") then
        return true
    end
    return false
end

-- Kiểm tra ẩn Võ Rồng (Dragon Talon) full Z/X/C từ nhiều nguồn
function StateReader.checkDragonTalonFullZXC()
    RuntimeState.TalonProbeSource = "NONE"
    RuntimeState.UsingNonDragonMelee = false

    -- 1. Attribute lưu trên acc / server
    if LocalPlayer:GetAttribute("DragonTalonFullZXC") == true
        or LocalPlayer:GetAttribute("DragonTalonV3Unlocked") == true then
        RuntimeState.HasDragonTalon = true
        RuntimeState.HasDragonTalonFullZXC = true
        RuntimeState.TalonProbeSource = "ATTRIBUTE"
        return true
    end

    -- 2. Quét Backpack & Character
    local backpack = LocalPlayer:FindFirstChildOfClass("Backpack")
    local char = LocalPlayer.Character
    local equippedMeleeName = nil

    for _, bag in ipairs({ char, backpack }) do
        if bag then
            for _, item in ipairs(bag:GetChildren()) do
                if item:IsA("Tool") then
                    local lower = string.lower(item.Name)
                    if bag == char and item.ToolTip == "Melee" then
                        equippedMeleeName = lower
                    end
                    if string.find(lower, "dragon talon") then
                        RuntimeState.HasDragonTalon = true
                        local masteryVal = item:FindFirstChild("Level") or item:FindFirstChild("Mastery")
                        local m = masteryVal and tonumber(masteryVal.Value) or 0
                        if m > RuntimeState.DragonTalonMastery then
                            RuntimeState.DragonTalonMastery = m
                        end
                        if m >= Config.DragonTalonFullMastery then
                            RuntimeState.HasDragonTalonFullZXC = true
                            RuntimeState.TalonProbeSource = "TOOL_MASTERY"
                            return true
                        end
                        local hasZ, hasX, hasC = false, false, false
                        for _, sub in ipairs(item:GetChildren()) do
                            local sn = string.upper(sub.Name)
                            if sn == "Z" then hasZ = true end
                            if sn == "X" then hasX = true end
                            if sn == "C" then hasC = true end
                        end
                        if hasZ and hasX and hasC then
                            RuntimeState.HasDragonTalonFullZXC = true
                            RuntimeState.TalonProbeSource = "TOOL_MOVES_ZXC"
                            return true
                        end
                        if bag == char and checkSkillsGuiUnlocked(lower) then
                            RuntimeState.HasDragonTalonFullZXC = true
                            RuntimeState.TalonProbeSource = "EQUIPPED_UI_ZXC"
                            return true
                        end
                    end
                end
            end
        end
    end

    if equippedMeleeName and not string.find(equippedMeleeName, "dragon talon") then
        RuntimeState.UsingNonDragonMelee = true
    end

    -- 3. Dò dữ liệu server qua CommF_ (an toàn, không bắt buộc)
    local serverCheck = safeInvokeCommF({ "BuyDragonTalon", true })
    if serverCheck == 1 or serverCheck == 2 or serverCheck == true then
        RuntimeState.HasDragonTalon = true
        RuntimeState.TalonProbeSource = "SERVER_COMMF"
        if RuntimeState.DragonTalonMastery >= Config.DragonTalonFullMastery then
            RuntimeState.HasDragonTalonFullZXC = true
            return true
        end
    end

    return RuntimeState.HasDragonTalonFullZXC
end

function StateReader.scanInventoryAndAttributes()
    local backpack = LocalPlayer:FindFirstChildOfClass("Backpack")
    local char = LocalPlayer.Character

    for _, bag in ipairs({ backpack, char }) do
        if bag then
            for _, item in ipairs(bag:GetChildren()) do
                local lower = string.lower(item.Name)
                if string.find(lower, "dragonheart") then
                    local m = item:FindFirstChild("Level") or item:FindFirstChild("Mastery")
                    RuntimeState.DragonheartMastery = math.max(RuntimeState.DragonheartMastery, (m and tonumber(m.Value)) or 1)
                elseif string.find(lower, "dragonstorm") then
                    local m = item:FindFirstChild("Level") or item:FindFirstChild("Mastery")
                    RuntimeState.DragonstormMastery = math.max(RuntimeState.DragonstormMastery, (m and tonumber(m.Value)) or 1)
                elseif string.find(lower, "hallow scythe") then
                    local m = item:FindFirstChild("Level") or item:FindFirstChild("Mastery")
                    RuntimeState.HallowScytheMastery = math.max(RuntimeState.HallowScytheMastery, (m and tonumber(m.Value)) or 1)
                elseif string.find(lower, "volcanic magnet") or string.find(lower, "magnet") then
                    RuntimeState.HasVolcanicMagnet = true
                end
            end
        end
    end

    if LocalPlayer:GetAttribute("HydraHeartPulled") == true then
        RuntimeState.HasHydraHeartPull = true
    end
    if type(LocalPlayer:GetAttribute("BeltCount")) == "number" then
        RuntimeState.BeltCount = LocalPlayer:GetAttribute("BeltCount")
    end

    StateReader.checkDragonTalonFullZXC()
end

function StateReader.refreshAll(tag)
    StateReader.detectSea()
    StateReader.readPlayerData()
    StateReader.scanInventoryAndAttributes()
    print(string.format(
        "[HRB-DATA][%s] Sea=%d | Lv=%d | Beli=%d | F=%d | Belt=%d/8 | Magnet=%s | TalonZXC=%s (%s, M=%d) | NonDragonMelee=%s | Dismissed=%s | Step=%s",
        tostring(tag or "TICK"),
        RuntimeState.SeaId,
        RuntimeState.Level,
        RuntimeState.Beli,
        RuntimeState.Fragments,
        RuntimeState.BeltCount,
        tostring(RuntimeState.HasVolcanicMagnet),
        tostring(RuntimeState.HasDragonTalonFullZXC),
        tostring(RuntimeState.TalonProbeSource),
        RuntimeState.DragonTalonMastery,
        tostring(RuntimeState.UsingNonDragonMelee),
        tostring(RuntimeState.TalonPromptDismissed),
        tostring(RuntimeState.ActiveStepName)
    ))
end

local function shouldShowTalonPopup()
    if RuntimeState.HasDragonTalonFullZXC then
        return false
    end
    local sessionKey = tostring(LocalPlayer.UserId) .. "_" .. tostring(game.JobId)
    if RuntimeState.TalonPromptSessionKey ~= sessionKey then
        RuntimeState.TalonPromptSessionKey = sessionKey
        RuntimeState.TalonPromptDismissed = false
    end
    if RuntimeState.TalonPromptDismissed then
        if (os.clock() - RuntimeState.TalonPromptDismissedAt) < Config.TalonPopupCooldown then
            return false
        end
    end
    return true
end

-- ----------------------------------------------------------------------------
-- MODULE 2: DI CHUYỂN & KIỂM TRA SEA TRƯỚC KHI SWEEP
-- ----------------------------------------------------------------------------
local Navigation = {}

function Navigation.getRoot()
    local char = LocalPlayer.Character
    if not char then return nil end
    local hrp = char:FindFirstChild("HumanoidRootPart")
    local hum = char:FindFirstChildOfClass("Humanoid")
    if not hrp or not hum or hum.Health <= 0 then return nil end
    return char, hrp, hum
end

function Navigation.travel(targetPos, portalPos)
    if RuntimeState.ManualControlLocked then return end
    local _, hrp = Navigation.getRoot()
    if not hrp or not targetPos then return end

    local dist = (targetPos - hrp.Position).Magnitude
    if dist <= 350 or not RuntimeState.HasPortalAccess or not portalPos then
        pcall(function() hrp.CFrame = CFrame.new(targetPos + Vector3.new(0, 6, 0)) end)
        return
    end

    if (portalPos - hrp.Position).Magnitude > 80 then
        pcall(function() hrp.CFrame = CFrame.new(portalPos + Vector3.new(0, 4, 0)) end)
        task.wait(0.55)
    end
    pcall(function() hrp.CFrame = CFrame.new(targetPos + Vector3.new(0, 6, 0)) end)
end

function Navigation.setSweep(enabled)
    if enabled then
        StateReader.detectSea()
        if RuntimeState.SeaId ~= Config.Combat.SweepRequiresSea then
            RuntimeState.SweepEnabled = false
            RuntimeState.CurrentTask = "Sai Sea (" .. tostring(RuntimeState.SeaId) .. "), chưa bật Sweep!"
            return false
        end
    end
    RuntimeState.SweepEnabled = enabled
    return true
end

-- ----------------------------------------------------------------------------
-- MODULE 3: CHIẾN ĐẤU (XOAY 4 NHÓM, GOM QUÁI, BẮN SÚNG RỒNG)
-- ----------------------------------------------------------------------------
local Combat = {}

local FourGroupRotation = {
    { key = "melee", skills = { "Z", "X", "C" } },
    { key = "fruit", skills = { "Z", "X", "C" } },
    { key = "sword", skills = { "Z", "X" } },
    { key = "gun",   skills = { "Z", "X" } },
}
local lastGroupIndex = 0

function Combat.equipTool(keyword)
    local char = LocalPlayer.Character
    local backpack = LocalPlayer:FindFirstChildOfClass("Backpack")
    if not char or not backpack then return nil end
    local lowerKey = string.lower(keyword)
    for _, item in ipairs(char:GetChildren()) do
        if item:IsA("Tool") and string.find(string.lower(item.Name), lowerKey) then
            return item
        end
    end
    for _, item in ipairs(backpack:GetChildren()) do
        if item:IsA("Tool") and string.find(string.lower(item.Name), lowerKey) then
            pcall(function() item.Parent = char end)
            return item
        end
    end
    return nil
end

function Combat.runFourGroupRotation(reasonLabel)
    if RuntimeState.ManualControlLocked then return end
    local nextIndex = math.random(1, #FourGroupRotation)
    if #FourGroupRotation > 1 and nextIndex == lastGroupIndex then
        nextIndex = (nextIndex % #FourGroupRotation) + 1
    end
    lastGroupIndex = nextIndex

    local chosen = FourGroupRotation[nextIndex]
    Combat.equipTool(chosen.key)
    local skill = chosen.skills[math.random(1, #chosen.skills)]
    RuntimeState.CurrentTask = string.format("%s (%s - %s)", reasonLabel, chosen.key, skill)

    safeInvokeCommF({ "Skill", skill })
    task.wait(0.6)
end

function Combat.pullEnemiesSafely(targetNameList)
    local _, hrp = Navigation.getRoot()
    local enemies = workspace:FindFirstChild("Enemies")
    if not hrp or not enemies then return 0 end

    local pulled = 0
    for _, mob in ipairs(enemies:GetChildren()) do
        local root = mob:FindFirstChild("HumanoidRootPart")
        local hum = mob:FindFirstChildOfClass("Humanoid")
        if root and hum and hum.Health > 0 then
            local allowed = true
            if targetNameList then
                allowed = false
                for _, name in ipairs(targetNameList) do
                    if string.find(string.lower(mob.Name), string.lower(name)) then
                        allowed = true
                        break
                    end
                end
            end
            if allowed then
                local dist = (root.Position - hrp.Position).Magnitude
                if dist <= Config.Combat.MaxPullDistance and dist > Config.Combat.SafeAttackDist then
                    pcall(function()
                        root.CFrame = CFrame.new(hrp.Position + hrp.CFrame.LookVector * Config.Combat.SafeAttackDist)
                    end)
                    pulled += 1
                end
            end
        end
    end
    return pulled
end

function Combat.fireDragonstormContinuous()
    Combat.equipTool("dragonstorm")
    safeInvokeCommF({ "Shoot" })
    task.wait(Config.Combat.GunFireDelay)
end

-- ----------------------------------------------------------------------------
-- MODULE 4: NÚI LỬA (XÓA LAVA, ĐI TRÊN NƯỚC, BỊT LỖ THỦNG)
-- ----------------------------------------------------------------------------
local Volcano = {}

function Volcano.clearLava()
    pcall(function()
        for _, obj in ipairs(workspace:GetDescendants()) do
            if obj:IsA("BasePart") and string.find(string.lower(obj.Name), "lava") then
                obj.CanCollide = false
                obj.Transparency = 1
                table.insert(RuntimeState.ActiveLavaBackup, obj)
            end
        end
    end)
end

function Volcano.runPrehistoricTask()
    Volcano.clearLava()
    Combat.runFourGroupRotation("Bịt lỗ thủng núi lửa")
    Combat.equipTool("melee")
    Combat.pullEnemiesSafely(nil)
end

-- ----------------------------------------------------------------------------
-- BỘ QUYẾT ĐỊNH BƯỚC ĐỘC QUYỀN (STEP MUTEX / STATE-DRIVEN)
-- ----------------------------------------------------------------------------
local function switchStep(stepName, fn)
    RuntimeState.StepToken += 1
    local myToken = RuntimeState.StepToken
    RuntimeState.ActiveStepName = stepName
    local ok, err = pcall(fn, myToken)
    if not ok then
        warn("[HRB-MUTEX] Lỗi tại bước " .. tostring(stepName) .. ":", err)
    end
end

local function decideAndRunNextStep()
    StateReader.refreshAll("DECIDE")

    -- 1. Kiểm tra Sea trước khi làm mọi việc / bật sweep
    if RuntimeState.SeaId ~= 3 then
        Navigation.setSweep(false)
        switchStep("MOVE_TO_SEA_3", function()
            RuntimeState.CurrentTask = "Chuyển từ Sea " .. tostring(RuntimeState.SeaId) .. " sang Sea 3..."
            task.wait(1.5)
        end)
        return
    end

    -- 2. Kiểm tra ẩn Võ Rồng Z/X/C (chỉ bật popup khi chưa đủ VÀ chưa bấm "Biết rồi" trong phiên/cooldown)
    if not RuntimeState.HasDragonTalonFullZXC and shouldShowTalonPopup() and not RuntimeState.ActiveBlockingPrompt then
        Navigation.setSweep(false)
        switchStep("BLOCK_MISSING_DRAGON_TALON", function()
            RuntimeState.CurrentTask = "Dừng: Thiếu Võ Rồng full Z/X/C"
            showBlockingGreenPopup(
                "THIẾU VÕ RỒNG Z/X/C",
                "Bạn phải có võ rồng nâng full chiêu z x c để kaitun chạy tiếp!!",
                function()
                    RuntimeState.TalonPromptDismissed = true
                    RuntimeState.TalonPromptDismissedAt = os.clock()
                end
            )
        end)
        return
    end

    -- 3. Chuỗi đai D1 -> D8
    if RuntimeState.BeltCount < 8 then
        if RuntimeState.NeedsFruitTradeBelt and not RuntimeState.ActiveBlockingPrompt then
            switchStep("BLOCK_TRADE_BELT", function()
                showBlockingGreenPopup("DỪNG NHẬN ĐAI", "Bạn cần trade 1 trái bất kì để nhận đai!")
            end)
            return
        end
        if RuntimeState.NeedsRandomDropBelt and not RuntimeState.ActiveBlockingPrompt then
            switchStep("BLOCK_DROP_BELT", function()
                showBlockingGreenPopup(
                    "DỪNG NHẬN ĐAI",
                    "Bạn cần quay trái rồi vứt cho acc phụ hay player khác rồi đưa lại cho bạn để nhận đai!"
                )
            end)
            return
        end
        if RuntimeState.BeltCount == 1 or RuntimeState.BeltCount == 6 then
            switchStep("SEA_EVENT_BELT", function()
                Combat.runFourGroupRotation("Đánh sự kiện biển (xoay 4 nhóm)")
            end)
            return
        end
        switchStep("BELTS_D1_TO_D8", function()
            RuntimeState.CurrentTask = string.format("Làm đai %d/8 (%s)", RuntimeState.BeltCount + 1, RuntimeState.BeltColor)
            Navigation.setSweep(true)
            Combat.equipTool("melee")
            Combat.pullEnemiesSafely(nil)
            task.wait(RuntimeState.LoopDelay)
        end)
        return
    end

    -- 4. Nam châm núi lửa & Port Town (bỏ qua boss)
    if not RuntimeState.HasVolcanicMagnet then
        switchStep("FARM_VOLCANIC_MAGNET", function()
            RuntimeState.CurrentTask = "Farm sắt tại Port Town (Pirate Millionaire / Pistol Billionaire)"
            Navigation.setSweep(true)
            Combat.equipTool("melee")
            Combat.pullEnemiesSafely(Config.PortTownTargets)
            task.wait(RuntimeState.LoopDelay)
        end)
        return
    end

    -- 5. Mastery 500 Kiếm rồng -> Súng rồng -> Hồng Hào
    if RuntimeState.DragonheartMastery < 500 then
        switchStep("MASTERY_DRAGONHEART", function()
            RuntimeState.CurrentTask = "Cày 500 Mastery Kiếm Rồng"
            Combat.equipTool("dragonheart")
            Combat.pullEnemiesSafely(Config.HauntedCastleTargets)
            task.wait(RuntimeState.LoopDelay)
        end)
        return
    end
    if RuntimeState.DragonstormMastery < 500 then
        switchStep("MASTERY_DRAGONSTORM", function()
            RuntimeState.CurrentTask = "Cày 500 Mastery Súng Rồng (liên hoàn)"
            Combat.fireDragonstormContinuous()
            Combat.pullEnemiesSafely(Config.HauntedCastleTargets)
        end)
        return
    end
    if RuntimeState.HallowScytheMastery < 500 then
        switchStep("MASTERY_HALLOW_SCYTHE", function()
            RuntimeState.CurrentTask = "Cày 500 Mastery Hồng Hào"
            Combat.equipTool("hallow scythe")
            Combat.pullEnemiesSafely(Config.HauntedCastleTargets)
            task.wait(RuntimeState.LoopDelay)
        end)
        return
    end

    -- 6. Tộc Rồng V1 -> V3 & thiếu Beli / Fragment
    if RuntimeState.DracoRaceTier < 3 then
        if RuntimeState.Beli < 1000000 then
            switchStep("FARM_BELI_HAUNTED", function()
                RuntimeState.CurrentTask = "Thiếu Beli - Farm xương Haunted Castle"
                Combat.equipTool("melee")
                Combat.pullEnemiesSafely(Config.HauntedCastleTargets)
                task.wait(RuntimeState.LoopDelay)
            end)
            return
        end
        switchStep("DRACO_V1_TO_V3", function()
            RuntimeState.CurrentTask = "Nâng Tộc Rồng V" .. tostring(RuntimeState.DracoRaceTier) .. " -> V3"
            Volcano.runPrehistoricTask()
            task.wait(RuntimeState.LoopDelay)
        end)
        return
    end

    -- 7. Gate kéo tim về Hydra (bắt buộc dừng nếu chưa kéo)
    if not RuntimeState.HasHydraHeartPull and not RuntimeState.ActiveBlockingPrompt then
        Navigation.setSweep(false)
        switchStep("BLOCK_HYDRA_HEART", function()
            RuntimeState.CurrentTask = "Dừng: Chưa kéo tim về Hydra"
            showBlockingGreenPopup(
                "YÊU CẦU KÉO TIM HYDRA",
                "Bạn phải tự kéo tim về hyra admin không hỗ trợ, bạn có thể vào shop admin đặt đơn kéo tim về tiki/hydra giá 50k để kaitun hoạt động tiếp!!"
            )
        end)
        return
    end

    -- 8. V4 & ổn định theo lựa chọn 1 / 2
    switchStep("DRACO_V4_AND_STABLE", function()
        local modeText = RuntimeState.SelectedOption == 1 and Config.Presets.Option1.Name
            or (RuntimeState.SelectedOption == 2 and Config.Presets.Option2.Name or "Chưa chọn hướng")
        RuntimeState.CurrentTask = "Đảo núi lửa / V4 (" .. modeText .. ")"
        Volcano.runPrehistoricTask()
        task.wait(RuntimeState.LoopDelay)
    end)
end

-- ----------------------------------------------------------------------------
-- KHỞI ĐỘNG THEO TỪNG NHỊP (STAGED LOADER + CHỐNG CHẾT VÒNG LẶP)
-- ----------------------------------------------------------------------------
local function startStagedLoop()
    task.spawn(function()
        local bootYields = { 0.8, 0.55, 0.45, 0.35 }
        for _, d in ipairs(bootYields) do
            task.wait(d)
        end
        print("[HRB-BOOT] Đã load xong các module, bắt đầu vòng lặp chính...")
        while true do
            if not RuntimeState.IsUnlocked or not RuntimeState.KaitunEnabled or RuntimeState.ManualControlLocked then
                task.wait(0.75)
            else
                local ok, err = pcall(decideAndRunNextStep)
                if not ok then
                    warn("[HRB-LOOP] Lỗi được bắt an toàn:", err)
                end
                task.wait(0.45)
            end
        end
    end)
end

-- ----------------------------------------------------------------------------
-- GIAO DIỆN MENU CHÍNH (HỒNG/HOA ANH ĐÀO) & GET KEY GATE
-- ----------------------------------------------------------------------------
local function buildMainMenu()
    local mainGui = Instance.new("ScreenGui")
    mainGui.Name = "HRB_KaitunDraco_MainUI"
    mainGui.ResetOnSpawn = false
    mainGui.IgnoreGuiInset = true
    mainGui.DisplayOrder = 999
    mainGui.Parent = PlayerGui

    local mainWindow = Instance.new("Frame")
    mainWindow.Size = UDim2.new(0.84, 0, 0.84, 0)
    mainWindow.Position = UDim2.new(0.08, 0, 0.08, 0)
    mainWindow.BackgroundColor3 = Color3.fromRGB(48, 20, 56)
    mainWindow.BorderSizePixel = 0
    mainWindow.Parent = mainGui
    addCorner(mainWindow, 16)
    addStroke(mainWindow, Color3.fromRGB(244, 114, 182), 2, 0.15)

    local bgArt = Instance.new("ImageLabel")
    bgArt.Size = UDim2.new(1, 0, 1, 0)
    bgArt.BackgroundTransparency = 1
    bgArt.Image = Config.CherryBlossomBgAssetId
    bgArt.ScaleType = Enum.ScaleType.Crop
    bgArt.Parent = mainWindow

    local topBar = Instance.new("Frame")
    topBar.Size = UDim2.new(0, 440, 0, 42)
    topBar.Position = UDim2.new(0.5, -220, 0, 14)
    topBar.BackgroundColor3 = Color3.fromRGB(45, 14, 54)
    topBar.BackgroundTransparency = 0.18
    topBar.BorderSizePixel = 0
    topBar.Parent = mainWindow
    addCorner(topBar, 10)
    addStroke(topBar, Color3.fromRGB(244, 114, 182), 1.6, 0.2)
    makeDraggable(mainWindow, topBar)

    local headerLabel = Instance.new("TextLabel")
    headerLabel.Size = UDim2.new(1, -20, 1, 0)
    headerLabel.Position = UDim2.new(0, 10, 0, 0)
    headerLabel.BackgroundTransparency = 1
    headerLabel.Font = Enum.Font.GothamBold
    headerLabel.TextSize = 15
    headerLabel.TextColor3 = Color3.fromRGB(255, 255, 255)
    headerLabel.Text = Config.MainHeader
    headerLabel.Parent = topBar

    local panel = Instance.new("Frame")
    panel.Size = UDim2.new(0.76, 0, 0.68, 0)
    panel.Position = UDim2.new(0.12, 0, 0.22, 0)
    panel.BackgroundColor3 = Color3.fromRGB(58, 22, 64)
    panel.BackgroundTransparency = 0.28
    panel.BorderSizePixel = 0
    panel.Parent = mainWindow
    addCorner(panel, 14)
    addStroke(panel, Color3.fromRGB(248, 165, 214), 1.4, 0.25)

    local layout = Instance.new("UIListLayout")
    layout.Padding = UDim.new(0, 10)
    layout.HorizontalAlignment = Enum.HorizontalAlignment.Center
    layout.Parent = panel

    local function createSwitchRow(order, titleText, subtitleText, activeColor, initialState, onToggle)
        local row = Instance.new("Frame")
        row.Size = UDim2.new(1, -24, 0, 68)
        row.LayoutOrder = order
        row.BackgroundColor3 = Color3.fromRGB(72, 30, 78)
        row.BackgroundTransparency = 0.25
        row.BorderSizePixel = 0
        row.Parent = panel
        addCorner(row, 10)

        local titleLbl = Instance.new("TextLabel")
        titleLbl.Size = UDim2.new(1, -96, 0, 24)
        titleLbl.Position = UDim2.new(0, 14, 0, subtitleText and 9 or 22)
        titleLbl.BackgroundTransparency = 1
        titleLbl.Font = Enum.Font.GothamBold
        titleLbl.TextSize = 15
        titleLbl.TextXAlignment = Enum.TextXAlignment.Left
        titleLbl.TextColor3 = Color3.fromRGB(255, 255, 255)
        titleLbl.Text = titleText
        titleLbl.Parent = row

        if subtitleText then
            local subLbl = Instance.new("TextLabel")
            subLbl.Size = UDim2.new(1, -96, 0, 20)
            subLbl.Position = UDim2.new(0, 14, 0, 34)
            subLbl.BackgroundTransparency = 1
            subLbl.Font = Enum.Font.GothamBold
            subLbl.TextSize = 12
            subLbl.TextXAlignment = Enum.TextXAlignment.Left
            subLbl.TextColor3 = Color3.fromRGB(254, 240, 138)
            subLbl.Text = subtitleText
            subLbl.Parent = row
        end

        local switchBtn = Instance.new("TextButton")
        switchBtn.Size = UDim2.new(0, 62, 0, 32)
        switchBtn.Position = UDim2.new(1, -76, 0.5, -16)
        switchBtn.BackgroundColor3 = initialState and activeColor or Color3.fromRGB(95, 92, 105)
        switchBtn.Text = ""
        switchBtn.BorderSizePixel = 0
        switchBtn.Parent = row
        addCorner(switchBtn, 999)

        local knob = Instance.new("Frame")
        knob.Size = UDim2.new(0, 26, 0, 26)
        knob.Position = initialState and UDim2.new(1, -29, 0.5, -13) or UDim2.new(0, 3, 0.5, -13)
        knob.BackgroundColor3 = Color3.fromRGB(255, 255, 255)
        knob.BorderSizePixel = 0
        knob.Parent = switchBtn
        addCorner(knob, 999)

        local isOn = initialState
        local function setState(state, fire)
            isOn = state
            switchBtn.BackgroundColor3 = isOn and activeColor or Color3.fromRGB(95, 92, 105)
            knob.Position = isOn and UDim2.new(1, -29, 0.5, -13) or UDim2.new(0, 3, 0.5, -13)
            if fire and onToggle then
                onToggle(isOn)
            end
        end

        switchBtn.MouseButton1Click:Connect(function()
            setState(not isOn, true)
        end)
        return setState
    end

    local setOpt1, setOpt2
    -- Mặc định BẬT kích hoạt tool Kaitun
    createSwitchRow(1, "Bật Kích hoạt tool Kaitun", nil, Color3.fromRGB(34, 197, 94), RuntimeState.KaitunEnabled, function(s)
        RuntimeState.KaitunEnabled = s
    end)
    -- Mặc định TẮT cả hai lựa chọn hướng
    setOpt1 = createSwitchRow(2, "Lựa chọn 1: 1v 2d 1x", "(1 Gear Vàng - 2 Gear Đỏ - 1 Gear Xanh)", Color3.fromRGB(236, 72, 153), false, function(s)
        if s then
            RuntimeState.SelectedOption = 1
            if setOpt2 then setOpt2(false, false) end
        elseif RuntimeState.SelectedOption == 1 then
            RuntimeState.SelectedOption = 0
        end
    end)
    setOpt2 = createSwitchRow(3, "Lựa chọn 2: 1v 2x 1d", "(1 Gear Vàng - 2 Gear Xanh - 1 Gear Đỏ)", Color3.fromRGB(236, 72, 153), false, function(s)
        if s then
            RuntimeState.SelectedOption = 2
            if setOpt1 then setOpt1(false, false) end
        elseif RuntimeState.SelectedOption == 2 then
            RuntimeState.SelectedOption = 0
        end
    end)

    startStagedLoop()
end

local function buildGatewayMenu()
    if not PlayerGui then return end
    local gatewayGui = Instance.new("ScreenGui")
    gatewayGui.Name = "HRB_Gateway_UI"
    gatewayGui.ResetOnSpawn = false
    gatewayGui.IgnoreGuiInset = true
    gatewayGui.DisplayOrder = 999
    gatewayGui.Parent = PlayerGui

    local card = Instance.new("Frame")
    card.Size = UDim2.new(0.82, 0, 0, 268)
    card.Position = UDim2.new(0.09, 0, 0.5, -134)
    card.BackgroundColor3 = Color3.fromRGB(20, 11, 36)
    card.BorderSizePixel = 0
    card.Parent = gatewayGui
    addCorner(card, 18)
    addStroke(card, Color3.fromRGB(139, 92, 246), 2, 0.15)
    makeDraggable(card)

    local titleLabel = Instance.new("TextLabel")
    titleLabel.Size = UDim2.new(1, -32, 0, 36)
    titleLabel.Position = UDim2.new(0, 16, 0, 22)
    titleLabel.BackgroundTransparency = 1
    titleLabel.Font = Enum.Font.GothamBold
    titleLabel.TextSize = 19
    titleLabel.TextColor3 = Color3.fromRGB(255, 255, 255)
    titleLabel.Text = Config.Title
    titleLabel.Parent = card

    local keyInput = Instance.new("TextBox")
    keyInput.Size = UDim2.new(1, -48, 0, 46)
    keyInput.Position = UDim2.new(0, 24, 0, 74)
    keyInput.BackgroundColor3 = Color3.fromRGB(29, 21, 44)
    keyInput.BorderSizePixel = 0
    keyInput.Font = Enum.Font.Gotham
    keyInput.TextSize = 14
    keyInput.PlaceholderText = "Nhập key của bạn tại đây..."
    keyInput.TextColor3 = Color3.fromRGB(255, 255, 255)
    keyInput.Parent = card
    addCorner(keyInput, 10)

    local verifyBtn = Instance.new("TextButton")
    verifyBtn.Size = UDim2.new(1, -48, 0, 46)
    verifyBtn.Position = UDim2.new(0, 24, 0, 194)
    verifyBtn.BackgroundColor3 = Color3.fromRGB(139, 92, 246)
    verifyBtn.BorderSizePixel = 0
    verifyBtn.Font = Enum.Font.GothamBold
    verifyBtn.TextSize = 14
    verifyBtn.TextColor3 = Color3.fromRGB(255, 255, 255)
    verifyBtn.Text = "Xác nhận key"
    verifyBtn.Parent = card
    addCorner(verifyBtn, 10)

    verifyBtn.MouseButton1Click:Connect(function()
        local cleaned = string.match(tostring(keyInput.Text or ""), "^%s*(.-)%s*$")
        if cleaned ~= "" and (Config.ValidKeys[cleaned] or (Config.AllowAnyNonEmptyKey and #cleaned >= 3)) then
            RuntimeState.IsUnlocked = true
            gatewayGui:Destroy()
            buildMainMenu()
        else
            keyInput.Text = ""
        end
    end)
end

buildGatewayMenu()