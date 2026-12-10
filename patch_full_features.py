from pathlib import Path

content = Path("web/templates/index.html").read_text(encoding="utf-8")

# 1. CSS Additions
css_target = "    /* 4. MAIN VIDEO FEED GRID */"
css_replacement = """    /* Watched Card Soft Green Eye-Comfort Tint */
    .yt-card.watched {
      background: rgba(16, 185, 129, 0.08) !important;
      border: 1px solid rgba(16, 185, 129, 0.22) !important;
      border-radius: 12px !important;
      padding: 6px !important;
      box-shadow: 0 4px 16px rgba(16, 185, 129, 0.06) !important;
    }
    .yt-card.watched:hover {
      background: rgba(16, 185, 129, 0.13) !important;
      border-color: rgba(16, 185, 129, 0.38) !important;
    }
    .yt-card.watched .yt-thumb-box {
      border-radius: 8px !important;
    }

    /* Watched Playlist Item Soft Green Background */
    .yt-pl-item.watched {
      background: rgba(16, 185, 129, 0.08) !important;
      border: 1px solid rgba(16, 185, 129, 0.22) !important;
      border-left: 3px solid #10b981 !important;
    }
    .yt-pl-item.watched:hover {
      background: rgba(16, 185, 129, 0.14) !important;
    }
    .yt-pl-item.playing.watched {
      background: rgba(16, 185, 129, 0.18) !important;
      border-left: 3px solid #34d399 !important;
    }

    /* Multi-Batch Switcher Styles */
    .yt-batch-pill {
      display: flex;
      align-items: center;
      gap: 6px;
      height: 32px;
      padding: 0 12px;
      border-radius: 16px;
      background: rgba(255, 255, 255, 0.08);
      border: 1px solid rgba(255, 255, 255, 0.16);
      color: #fff;
      font-size: 12.5px;
      font-weight: 600;
      cursor: pointer;
      transition: all 0.15s;
      white-space: nowrap;
    }
    .yt-batch-pill:hover {
      background: rgba(255, 255, 255, 0.14);
      border-color: rgba(255, 255, 255, 0.3);
    }
    .yt-batch-menu {
      position: absolute;
      top: 38px;
      left: 0;
      width: 240px;
      background: #18181b;
      border: 1px solid rgba(255, 255, 255, 0.15);
      border-radius: 12px;
      box-shadow: 0 12px 32px rgba(0, 0, 0, 0.85);
      padding: 6px;
      z-index: 2000;
      display: flex;
      flex-direction: column;
      gap: 4px;
    }
    .yt-batch-opt {
      padding: 8px 12px;
      border-radius: 8px;
      cursor: pointer;
      transition: background 0.15s;
    }
    .yt-batch-opt:hover {
      background: rgba(255, 255, 255, 0.08);
    }
    .yt-batch-opt.active {
      background: rgba(56, 189, 248, 0.15);
      border: 1px solid rgba(56, 189, 248, 0.35);
    }

    /* 4. MAIN VIDEO FEED GRID */"""

assert css_target in content, "css_target not found"
content = content.replace(css_target, css_replacement, 1)

# 2. Navbar Left: Add Multi-Batch Switcher
nav_left_target = """    <div class="yt-nav-left">
      <button class="yt-icon-btn yt-hamburger-btn" onclick="toggleSidebar()" title="Guide">☰</button>
      <a href="#" class="yt-logo-wrap" onclick="returnToHome()">
        <div class="yt-logo-badge"></div>
        <span class="yt-logo-text">PrahaarTube</span>
        <span class="yt-logo-sub">IN</span>
      </a>
    </div>"""

nav_left_replacement = """    <div class="yt-nav-left">
      <button class="yt-icon-btn yt-hamburger-btn" onclick="toggleSidebar()" title="Guide">☰</button>
      <a href="#" class="yt-logo-wrap" onclick="returnToHome()">
        <div class="yt-logo-badge"></div>
        <span class="yt-logo-text">PrahaarTube</span>
        <span class="yt-logo-sub">IN</span>
      </a>

      <!-- Multi-Batch / Channel Switcher Dropdown -->
      <div class="yt-batch-switcher-box" id="batchSwitcherBox" style="position: relative; margin-left: 10px;">
        <button class="yt-batch-pill" id="btnBatchSwitcher" onclick="toggleBatchDropdown(event)" title="Switch Active Course Batch / Channel">
          🎓 <span id="activeBatchTitle">All Batches</span> <span style="font-size: 10px; opacity: 0.6; margin-left: 2px;">▼</span>
        </button>
        <div class="yt-batch-menu" id="batchMenuDropdown" style="display: none;">
          <div class="yt-batch-opt active" id="optBatchAll" onclick="selectCourseBatch(null, 'All Batches')">
            <div style="font-weight: 700; color: #fff;">🏢 All Batches</div>
            <div style="font-size: 11px; color: var(--yt-text-secondary);" id="batchAllCount">1,814 files combined</div>
          </div>
          <div class="yt-batch-opt" id="optBatchPrahaar" onclick="selectCourseBatch(-1004454195218, 'Prahaar 4.0')">
            <div style="font-weight: 700; color: #38bdf8;">⚡ Prahaar 4.0</div>
            <div style="font-size: 11px; color: var(--yt-text-secondary);">Batch 4.0 Channel</div>
          </div>
          <div class="yt-batch-opt" id="optBatchVidyagram" onclick="selectCourseBatch(-1004392328261, 'Abhinay Sir Vidyagram')">
            <div style="font-weight: 700; color: #10b981;">📘 Abhinay Sir Vidyagram</div>
            <div style="font-size: 11px; color: var(--yt-text-secondary);">Vidyagram Free Batches</div>
          </div>
        </div>
      </div>
    </div>"""

assert nav_left_target in content, "nav_left_target not found"
content = content.replace(nav_left_target, nav_left_replacement, 1)

# 3. Navbar Right: Add Exam Countdown Pacing Pill
nav_right_target = """      <div class="yt-streak-pill" id="navbarStreakPill" onclick="openStudyStreakModal()" title="Daily Study Streak & Habit Tracker">"""
nav_right_replacement = """      <!-- Exam Countdown Pacing Pill -->
      <div class="yt-streak-pill" id="navbarExamCountdownPill" onclick="openAnalyticsView()" title="Exam Countdown & Daily Pacing Meter" style="background: rgba(245, 158, 11, 0.15); border: 1px solid rgba(245, 158, 11, 0.35); color: #f59e0b; cursor: pointer;">
        ⏱️ <span id="examCountdownDaysLabel">Exam: Loading...</span>
      </div>

      <div class="yt-streak-pill" id="navbarStreakPill" onclick="openStudyStreakModal()" title="Daily Study Streak & Habit Tracker">"""

assert nav_right_target in content, "nav_right_target not found"
content = content.replace(nav_right_target, nav_right_replacement, 1)

# 4. Watch View: Add Speed options (2.25x, 2.5x) and Vocal Clarity Booster button
speed_target = """                  <div class="yt-speed-item" onclick="setPlaybackSpeed(2.0)">2.0x</div>
                </div>
              </div>"""

speed_replacement = """                  <div class="yt-speed-item" onclick="setPlaybackSpeed(2.0)">2.0x</div>
                  <div class="yt-speed-item" onclick="setPlaybackSpeed(2.25)">2.25x</div>
                  <div class="yt-speed-item" onclick="setPlaybackSpeed(2.5)">2.5x (Super Fast)</div>
                </div>
              </div>

              <!-- 🔊 Vocal Clarity Booster Button for 2x & 2.5x -->
              <button class="yt-action-pill" id="vocalBoosterBtn" onclick="toggleVocalClarity()" title="Vocal Clarity Booster (Speech Enhancement for 2x & 2.5x Speed)">
                🔊 <span id="vocalBoosterLabel">Vocal Clarity: OFF</span>
              </button>"""

assert speed_target in content, "speed_target not found"
content = content.replace(speed_target, speed_replacement, 1)

# 5. Connect Sidebar "Analytics & Scores"
nav_analytics_target = """      <div class="yt-nav-item sidebar-collapsible" onclick="openAnalyticsModal()">
        <span class="yt-nav-icon">📊</span> <span>Analytics & Scores</span>
      </div>"""

nav_analytics_replacement = """      <div class="yt-nav-item sidebar-collapsible" id="navAnalytics" onclick="openAnalyticsView()">
        <span class="yt-nav-icon">📊</span> <span>Analytics & Scores</span>
      </div>"""

assert nav_analytics_target in content, "nav_analytics_target not found"
content = content.replace(nav_analytics_target, nav_analytics_replacement, 1)

# 6. Add Analytics Dashboard View right after SyncHistoryView
sync_view_end_marker = """            <div style="display: flex; justify-content: space-between; font-size: 12.5px;">
              <span style="color: var(--yt-text-secondary);">Lightsail Disk:</span>
              <span style="color: #22c55e; font-weight: 600;">Auto-Pruned (0 GB)</span>
            </div>
          </div>
        </div>
      </div>"""

analytics_view_block = sync_view_end_marker + """

      <!-- View 1e: Detailed Progress & Analytics Dashboard -->
      <div id="analyticsDashboardView" class="yt-history-view" style="display: none;">
        <div class="yt-history-list-wrap">
          <!-- Top Header -->
          <div style="display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 12px; margin-bottom: 20px;">
            <div>
              <h2 style="font-size: 24px; font-weight: 800; color: #fff; display: flex; align-items: center; gap: 10px; margin: 0 0 4px 0;">
                📊 <span>Progress & Analytics Dashboard</span>
              </h2>
              <p style="font-size: 13px; color: var(--yt-text-secondary); margin: 0;">
                Real-time syllabus completion, study time across all devices, and exam countdown pacing.
              </p>
            </div>
            <div style="display: flex; gap: 8px;">
              <button class="yt-action-pill" onclick="openTargetExamModal()" style="background: rgba(245, 158, 11, 0.15); color: #f59e0b; border: 1px solid rgba(245, 158, 11, 0.4); font-weight: 700;">
                ⏱️ Edit Target Exam
              </button>
              <button class="yt-action-pill" id="btnOpenStudyPassTop" onclick="openStudyPassModal()" style="background: rgba(147, 51, 234, 0.15); color: #c084fc; border: 1px solid rgba(147, 51, 234, 0.4); font-weight: 700;">
                🎟️ Multi-Device Passes
              </button>
            </div>
          </div>

          <!-- Section 1: Exam Target & Pacing Banner -->
          <div class="yt-analytics-card" style="background: linear-gradient(135deg, rgba(245, 158, 11, 0.12), rgba(239, 68, 68, 0.08)); border: 1px solid rgba(245, 158, 11, 0.3); border-radius: 14px; padding: 20px; margin-bottom: 20px;">
            <div style="display: flex; justify-content: space-between; align-items: flex-start; flex-wrap: wrap; gap: 14px;">
              <div>
                <span style="font-size: 12px; font-weight: 700; color: #f59e0b; letter-spacing: 0.5px; text-transform: uppercase;">🎯 Target Exam Countdown</span>
                <h3 style="font-size: 22px; font-weight: 800; color: #fff; margin: 4px 0 6px 0;" id="analyticsExamTitle">SSC CGL Tier-1</h3>
                <div style="font-size: 14px; color: #e2e8f0; line-height: 1.5;" id="analyticsPacingStatement">
                  Loading target pacing...
                </div>
              </div>
              <div style="text-align: right; background: rgba(0,0,0,0.4); padding: 12px 18px; border-radius: 12px; border: 1px solid rgba(255,255,255,0.08);">
                <div style="font-size: 32px; font-weight: 900; color: #f59e0b;" id="analyticsDaysLeftNum">--</div>
                <div style="font-size: 11px; color: var(--yt-text-secondary); text-transform: uppercase; font-weight: 600;">Days Remaining</div>
              </div>
            </div>
          </div>

          <!-- Section 2: Daily Goal Tracker Card -->
          <div class="yt-analytics-card" style="background: #18181b; border: 1px solid rgba(255, 255, 255, 0.08); border-radius: 14px; padding: 20px; margin-bottom: 20px;">
            <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px;">
              <h4 style="font-size: 16px; font-weight: 700; color: #fff; margin: 0; display: flex; align-items: center; gap: 8px;">
                🎯 <span>Daily Study Goal</span>
              </h4>
              <button class="yt-action-pill" onclick="openGoalEditModal()" style="font-size: 11px; padding: 4px 10px; background: rgba(255,255,255,0.06);">
                ✏️ Edit Goal
              </button>
            </div>
            <div style="display: flex; align-items: center; justify-content: space-between; margin-bottom: 8px; font-size: 13px;">
              <span style="color: var(--yt-text-secondary);" id="goalProgressLabel">Today: 0 / 120 mins</span>
              <span style="font-weight: 700; color: #10b981;" id="goalProgressPercent">0%</span>
            </div>
            <div style="height: 10px; background: rgba(255,255,255,0.1); border-radius: 10px; overflow: hidden; margin-bottom: 10px;">
              <div id="goalProgressBarFill" style="height: 100%; width: 0%; background: linear-gradient(90deg, #10b981, #06b6d4); border-radius: 10px; transition: width 0.5s ease;"></div>
            </div>
            <div id="goalCelebrationBadge" style="display: none; padding: 8px 12px; border-radius: 8px; background: rgba(16, 185, 129, 0.15); border: 1px solid rgba(16, 185, 129, 0.3); color: #34d399; font-size: 12px; font-weight: 600;">
              🎉 Fantastic discipline! Today's study goal is 100% completed! Keep it up!
            </div>
          </div>

          <!-- Section 3: Subject-wise Syllabus Completion Progress Bars -->
          <div class="yt-analytics-card" style="background: #18181b; border: 1px solid rgba(255, 255, 255, 0.08); border-radius: 14px; padding: 20px; margin-bottom: 20px;">
            <h4 style="font-size: 16px; font-weight: 700; color: #fff; margin: 0 0 16px 0; display: flex; align-items: center; gap: 8px;">
              📚 <span>Syllabus Completion by Subject</span>
            </h4>
            <div id="subjectProgressBarsContainer" style="display: flex; flex-direction: column; gap: 14px;">
              <div style="text-align: center; padding: 20px; color: var(--yt-text-secondary);">Loading subject progress...</div>
            </div>
          </div>

          <!-- Section 4: Weekly Study Activity Chart -->
          <div class="yt-analytics-card" style="background: #18181b; border: 1px solid rgba(255, 255, 255, 0.08); border-radius: 14px; padding: 20px;">
            <h4 style="font-size: 16px; font-weight: 700; color: #fff; margin: 0 0 16px 0; display: flex; align-items: center; gap: 8px;">
              📅 <span>Weekly Study Minutes (Combined Phone & Laptop)</span>
            </h4>
            <div id="weeklyActivityChartContainer" style="display: flex; align-items: flex-end; justify-content: space-between; height: 120px; padding-top: 10px; gap: 8px;">
              <!-- 7 day bars -->
            </div>
          </div>
        </div>

        <!-- Right Quick Stats Sidebar -->
        <div class="yt-history-controls-card">
          <h3 style="font-size: 16px; font-weight: 700; color: #fff; margin: 0;">Quick Summary</h3>
          <div style="display: flex; flex-direction: column; gap: 12px; margin-top: 12px;">
            <div style="background: rgba(255,255,255,0.04); padding: 12px; border-radius: 10px; border: 1px solid rgba(255,255,255,0.06);">
              <div style="font-size: 11px; color: var(--yt-text-secondary); text-transform: uppercase;">Total Course Library</div>
              <div style="font-size: 20px; font-weight: 800; color: #38bdf8; margin-top: 2px;" id="statTotalLibFiles">1,814 items</div>
            </div>
            <div style="background: rgba(255,255,255,0.04); padding: 12px; border-radius: 10px; border: 1px solid rgba(255,255,255,0.06);">
              <div style="font-size: 11px; color: var(--yt-text-secondary); text-transform: uppercase;">Watched Lectures</div>
              <div style="font-size: 20px; font-weight: 800; color: #10b981; margin-top: 2px;" id="statWatchedLectures">-- / --</div>
            </div>
            <div style="background: rgba(255,255,255,0.04); padding: 12px; border-radius: 10px; border: 1px solid rgba(255,255,255,0.06);">
              <div style="font-size: 11px; color: var(--yt-text-secondary); text-transform: uppercase;">Today's Study Time</div>
              <div style="font-size: 20px; font-weight: 800; color: #f59e0b; margin-top: 2px;" id="statTodayMinutes">0 mins</div>
            </div>
          </div>
        </div>
      </div>"""

assert sync_view_end_marker in content, "sync_view_end_marker not found"
content = content.replace(sync_view_end_marker, analytics_view_block, 1)

# 7. Add Modals: Study Pass Modal & Target Exam Modal
modals_target = """  <!-- MODAL 1: AUTH & TELEGRAM LOGIN -->"""
modals_replacement = """  <!-- MODAL: MULTI-DEVICE GUEST STUDY PASSES -->
  <div class="yt-modal-backdrop" id="studyPassModal">
    <div class="yt-modal" style="max-width: 580px;">
      <div class="yt-modal-header">
        <h3>🎟️ Multi-Device Guest Study Passes</h3>
        <button class="yt-icon-btn" onclick="closeStudyPassModal()">✕</button>
      </div>
      <div class="yt-modal-body">
        <p style="font-size: 13px; color: var(--yt-text-secondary); margin-bottom: 16px;">
          Generate a time-limited guest access link. Your friend or family member can watch all lectures & PDFs on their phone/laptop <strong>without needing your Telegram login OTP or AWS admin credentials</strong>.
        </p>

        <!-- Pass Generator Box -->
        <div style="background: rgba(255,255,255,0.04); padding: 14px; border-radius: 10px; border: 1px solid rgba(255,255,255,0.08); margin-bottom: 20px;">
          <h4 style="font-size: 14px; font-weight: 700; color: #fff; margin-bottom: 10px;">➕ Create New Study Pass</h4>
          <div style="display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 10px;">
            <input type="text" id="passLabelInput" class="yt-input" placeholder="Label (e.g. My Brother / Rahul)" style="flex: 2; min-width: 160px; margin: 0;">
            <select id="passDurationSelect" class="yt-input" style="flex: 1; min-width: 120px; margin: 0; background: #242424; color: #fff;">
              <option value="24">24 Hours</option>
              <option value="168" selected>7 Days</option>
              <option value="720">30 Days</option>
              <option value="2160">90 Days</option>
            </select>
            <button class="yt-action-pill" onclick="generateNewStudyPass()" style="background: linear-gradient(135deg, #9333ea, #6366f1); color: #fff; font-weight: 700; border: none; padding: 0 16px;">
              Generate Link
            </button>
          </div>
          <div id="passGeneratedResultBox" style="display: none; padding: 10px; background: rgba(16, 185, 129, 0.12); border: 1px solid rgba(16, 185, 129, 0.3); border-radius: 8px; margin-top: 10px;">
            <div style="font-size: 12px; color: #34d399; font-weight: 700;">✅ Study Pass Link Generated:</div>
            <div style="display: flex; gap: 8px; margin-top: 6px;">
              <input type="text" id="passGeneratedLinkText" readonly style="flex: 1; background: #111; color: #38bdf8; border: 1px solid rgba(255,255,255,0.1); border-radius: 6px; padding: 6px 10px; font-size: 12px;">
              <button class="yt-action-pill" onclick="copyGeneratedPassLink()" style="background: #2563eb; color: #fff; font-size: 12px; font-weight: 600;">
                📋 Copy Link
              </button>
            </div>
          </div>
        </div>

        <!-- Active Passes List -->
        <h4 style="font-size: 14px; font-weight: 700; color: #fff; margin-bottom: 10px;">Active Passes</h4>
        <div id="activePassesListContainer" style="max-height: 220px; overflow-y: auto; display: flex; flex-direction: column; gap: 8px;">
          <div style="text-align: center; padding: 20px; color: var(--yt-text-secondary); font-size: 12px;">Loading active passes...</div>
        </div>
      </div>
    </div>
  </div>

  <!-- MODAL: EDIT TARGET EXAM & COUNTDOWN -->
  <div class="yt-modal-backdrop" id="targetExamModal">
    <div class="yt-modal" style="max-width: 440px;">
      <div class="yt-modal-header">
        <h3>⏱️ Target Exam Countdown Setup</h3>
        <button class="yt-icon-btn" onclick="closeTargetExamModal()">✕</button>
      </div>
      <div class="yt-modal-body">
        <label style="font-size: 12px; color: var(--yt-text-secondary); display: block; margin-bottom: 6px;">Target Exam Name:</label>
        <input type="text" id="inputTargetExamName" class="yt-input" value="SSC CGL 2027 Tier-1" placeholder="e.g. SSC CGL 2027 Tier-1">

        <label style="font-size: 12px; color: var(--yt-text-secondary); display: block; margin: 12px 0 6px 0;">Exam Date:</label>
        <input type="date" id="inputTargetExamDate" class="yt-input" value="2027-07-15" style="background: #242424; color: #fff;">

        <button class="yt-action-pill" onclick="saveTargetExamDetails()" style="width: 100%; justify-content: center; margin-top: 16px; background: linear-gradient(135deg, #f59e0b, #ef4444); color: #fff; font-weight: 700; border: none; padding: 10px;">
          Save Target Exam & Pacing
        </button>
      </div>
    </div>
  </div>

  <!-- MODAL: EDIT DAILY STUDY GOAL -->
  <div class="yt-modal-backdrop" id="goalEditModal">
    <div class="yt-modal" style="max-width: 440px;">
      <div class="yt-modal-header">
        <h3>🎯 Set Daily Study Goal</h3>
        <button class="yt-icon-btn" onclick="closeGoalEditModal()">✕</button>
      </div>
      <div class="yt-modal-body">
        <label style="font-size: 12px; color: var(--yt-text-secondary); display: block; margin-bottom: 6px;">Goal Type:</label>
        <select id="selectGoalType" class="yt-input" style="background: #242424; color: #fff; margin-bottom: 12px;" onchange="updateGoalUnitLabel()">
          <option value="minutes" selected>Watch Time (Minutes / Hours)</option>
          <option value="lectures">Lectures Completed (Count)</option>
        </select>

        <label style="font-size: 12px; color: var(--yt-text-secondary); display: block; margin-bottom: 6px;" id="lblGoalTarget">Target Minutes (e.g. 120 = 2 hours):</label>
        <input type="number" id="inputGoalTargetVal" class="yt-input" value="120" min="10" max="1440">

        <button class="yt-action-pill" onclick="saveDailyGoalSetting()" style="width: 100%; justify-content: center; margin-top: 16px; background: linear-gradient(135deg, #10b981, #0284c7); color: #fff; font-weight: 700; border: none; padding: 10px;">
          Save Daily Goal
        </button>
      </div>
    </div>
  </div>

  <!-- MODAL 1: AUTH & TELEGRAM LOGIN -->"""

assert modals_target in content, "modals_target not found"
content = content.replace(modals_target, modals_replacement, 1)

# 8. JavaScript Updates
# In createYouTubeCard: add watched class
card_target = """    function createYouTubeCard(item) {
      const card = document.createElement('div');
      card.className = 'yt-card';"""

card_replacement = """    function createYouTubeCard(item) {
      const isWatched = item.watch_status === 'watched';
      const card = document.createElement('div');
      card.className = `yt-card ${isWatched ? 'watched' : ''}`;"""

assert card_target in content, "card_target not found"
content = content.replace(card_target, card_replacement, 1)

# In renderChapterPlaylist: add watched class
pl_target = """        const isCur = item.message_id === currentPlayingItem.message_id;
        const el = document.createElement('div');
        el.className = `yt-pl-item ${isCur ? 'playing' : ''}`;"""

pl_replacement = """        const isCur = item.message_id === currentPlayingItem.message_id;
        const isWatched = item.watch_status === 'watched';
        const el = document.createElement('div');
        el.className = `yt-pl-item ${isCur ? 'playing' : ''} ${isWatched ? 'watched' : ''}`;"""

assert pl_target in content, "pl_target not found"
content = content.replace(pl_target, pl_replacement, 1)

# In returnToHome: hide analytics view
home_target = """      document.getElementById('chaptersView').style.display = 'none';
      document.getElementById('chapterBreadcrumbBar').style.display = 'none';
      document.getElementById('categoryChipsBar').style.display = 'flex';
      document.getElementById('historyView').classList.remove('active');
      const syncView = document.getElementById('syncHistoryView');
      if (syncView) {
        syncView.classList.remove('active');
        syncView.style.display = 'none';
      }"""

home_replacement = """      document.getElementById('chaptersView').style.display = 'none';
      document.getElementById('chapterBreadcrumbBar').style.display = 'none';
      document.getElementById('categoryChipsBar').style.display = 'flex';
      document.getElementById('historyView').classList.remove('active');
      const syncView = document.getElementById('syncHistoryView');
      if (syncView) {
        syncView.classList.remove('active');
        syncView.style.display = 'none';
      }
      const analyticsView = document.getElementById('analyticsDashboardView');
      if (analyticsView) {
        analyticsView.classList.remove('active');
        analyticsView.style.display = 'none';
      }
      const navAnalytics = document.getElementById('navAnalytics');
      if (navAnalytics) navAnalytics.classList.remove('active');"""

assert home_target in content, "home_target not found"
content = content.replace(home_target, home_replacement, 1)

# In popstate: handle analytics
popstate_target = """      if (state.view === 'sync-history') {
        closeTheaterView(false);
        openSyncHistoryView(false);
        return;
      }"""

popstate_replacement = """      if (state.view === 'sync-history') {
        closeTheaterView(false);
        openSyncHistoryView(false);
        return;
      }

      if (state.view === 'analytics') {
        closeTheaterView(false);
        openAnalyticsView(false);
        return;
      }"""

assert popstate_target in content, "popstate_target not found"
content = content.replace(popstate_target, popstate_replacement, 1)

# In DOMContentLoaded: check tab=analytics and check pass
dom_target = """      const tabParam = urlParams.get('tab');
      if (tabParam === 'sync-history') {
        openSyncHistoryView(false);
      } else if (tabParam === 'history') {
        openHistoryView(false);
      }"""

dom_replacement = """      const tabParam = urlParams.get('tab');
      if (tabParam === 'sync-history') {
        openSyncHistoryView(false);
      } else if (tabParam === 'history') {
        openHistoryView(false);
      } else if (tabParam === 'analytics') {
        openAnalyticsView(false);
      }

      // Check guest study pass
      checkGuestPassMode();
      loadAnalyticsData();
      loadChannelsList();"""

assert dom_target in content, "dom_target not found"
content = content.replace(dom_target, dom_replacement, 1)

# Add all functions right before </script>
js_end_marker = "  </script>\n\n  <!-- YOUTUBE NATIVE MOBILE BOTTOM NAVIGATION BAR -->"

new_functions_block = """
    // ==========================================
    // 15. MULTI-BATCH & CHANNEL SWITCHER LOGIC
    // ==========================================
    let currentSelectedBatch = null;

    function toggleBatchDropdown(e) {
      if (e) e.stopPropagation();
      const menu = document.getElementById('batchMenuDropdown');
      if (!menu) return;
      menu.style.display = menu.style.display === 'none' ? 'flex' : 'none';
    }

    document.addEventListener('click', (e) => {
      const box = document.getElementById('batchSwitcherBox');
      if (box && !box.contains(e.target)) {
        const menu = document.getElementById('batchMenuDropdown');
        if (menu) menu.style.display = 'none';
      }
    });

    async function selectCourseBatch(channelId, title) {
      currentSelectedBatch = channelId;
      document.getElementById('activeBatchTitle').textContent = title;
      const menu = document.getElementById('batchMenuDropdown');
      if (menu) menu.style.display = 'none';

      document.querySelectorAll('.yt-batch-opt').forEach(el => el.classList.remove('active'));
      if (!channelId) {
        document.getElementById('optBatchAll')?.classList.add('active');
      } else if (channelId === -1004454195218) {
        document.getElementById('optBatchPrahaar')?.classList.add('active');
      } else if (channelId === -1004392328261) {
        document.getElementById('optBatchVidyagram')?.classList.add('active');
      }

      showShortcutToast(`🎓 Switched Batch: ${title}`);
      await loadCatalog();
      if (document.getElementById('syncHistoryView').style.display !== 'none') {
        loadSyncTimeline();
      }
      if (document.getElementById('analyticsDashboardView').style.display !== 'none') {
        loadAnalyticsData();
      }
    }

    async function loadChannelsList() {
      try {
        const res = await fetch('/api/channels/list');
        const data = await res.json();
        if (data.status === 'success' && data.channels) {
          const prahaar = data.channels.find(c => c.channel_id === -1004454195218);
          const vidyagram = data.channels.find(c => c.channel_id === -1004392328261);
          if (prahaar) {
            const el = document.getElementById('batchPrahaarCount');
            if (el) el.textContent = `${prahaar.total_items} files (${prahaar.video_count} vids, ${prahaar.pdf_count} PDFs)`;
          }
          if (vidyagram) {
            const el = document.getElementById('batchVidyagramCount');
            if (el) el.textContent = `${vidyagram.total_items} files (${vidyagram.video_count} vids, ${vidyagram.pdf_count} PDFs)`;
          }
        }
      } catch (e) {}
    }

    // ==========================================
    // 16. VOCAL CLARITY BOOSTER (WEB AUDIO API)
    // ==========================================
    let audioCtx = null;
    let audioSource = null;
    let clarityHighpass = null;
    let clarityPresence = null;
    let clarityCompressor = null;
    let isVocalClarityOn = false;

    function initAudioNodes() {
      const video = document.getElementById('htmlVideoPlayer');
      if (!video || audioCtx) return;
      try {
        const AudioContext = window.AudioContext || window.webkitAudioContext;
        audioCtx = new AudioContext();
        audioSource = audioCtx.createMediaElementSource(video);

        // 1. Highpass filter (< 160Hz cut) - removes low-end mic thumps & hum
        clarityHighpass = audioCtx.createBiquadFilter();
        clarityHighpass.type = 'highpass';
        clarityHighpass.frequency.value = 160;

        // 2. Presence peaking filter (+6dB at 2.4kHz) - clarifies human speech consonants
        clarityPresence = audioCtx.createBiquadFilter();
        clarityPresence.type = 'peaking';
        clarityPresence.frequency.value = 2400;
        clarityPresence.Q.value = 1.0;
        clarityPresence.gain.value = 6;

        // 3. Dynamic Compressor to level teacher voice volume
        clarityCompressor = audioCtx.createDynamicsCompressor();
        clarityCompressor.threshold.setValueAtTime(-24, audioCtx.currentTime);
        clarityCompressor.knee.setValueAtTime(30, audioCtx.currentTime);
        clarityCompressor.ratio.setValueAtTime(12, audioCtx.currentTime);
        clarityCompressor.attack.setValueAtTime(0.003, audioCtx.currentTime);
        clarityCompressor.release.setValueAtTime(0.25, audioCtx.currentTime);

        // Default connect direct
        audioSource.connect(audioCtx.destination);
      } catch (err) {
        console.warn('Web Audio API note:', err);
      }
    }

    function toggleVocalClarity() {
      initAudioNodes();
      if (!audioCtx) return;
      if (audioCtx.state === 'suspended') audioCtx.resume();

      isVocalClarityOn = !isVocalClarityOn;
      const btn = document.getElementById('vocalBoosterBtn');
      const lbl = document.getElementById('vocalBoosterLabel');

      try {
        audioSource.disconnect();
        if (isVocalClarityOn) {
          // Chain: Source -> Highpass -> Presence -> Compressor -> Destination
          audioSource.connect(clarityHighpass);
          clarityHighpass.connect(clarityPresence);
          clarityPresence.connect(clarityCompressor);
          clarityCompressor.connect(audioCtx.destination);

          btn.style.background = 'linear-gradient(135deg, #10b981, #059669)';
          btn.style.color = '#fff';
          lbl.textContent = 'Vocal Clarity: ON';
          showShortcutToast('🔊 Vocal Clarity Booster: Active (Clear 2x Speech)');
        } else {
          audioSource.connect(audioCtx.destination);
          btn.style.background = 'rgba(255,255,255,0.08)';
          btn.style.color = 'var(--yt-text-primary)';
          lbl.textContent = 'Vocal Clarity: OFF';
          showShortcutToast('🔇 Vocal Clarity Booster: Disabled');
        }
      } catch (e) {
        console.warn('Vocal clarity toggle error:', e);
      }
    }

    // ==========================================
    // 17. PROGRESS & ANALYTICS DASHBOARD
    // ==========================================
    async function openAnalyticsView(pushHistory = true) {
      // Sidebar active states
      document.querySelectorAll('.yt-sidebar .yt-nav-item').forEach(el => el.classList.remove('active'));
      const aNav = document.getElementById('navAnalytics');
      if (aNav) aNav.classList.add('active');

      closeTheaterView(false);
      const feedView = document.getElementById('browseFeedView');
      if (feedView) feedView.style.display = 'none';
      const chapView = document.getElementById('chaptersView');
      if (chapView) chapView.style.display = 'none';
      const chapBreadcrumb = document.getElementById('chapterBreadcrumbBar');
      if (chapBreadcrumb) chapBreadcrumb.style.display = 'none';
      const histView = document.getElementById('historyView');
      if (histView) histView.classList.remove('active');
      const syncView = document.getElementById('syncHistoryView');
      if (syncView) {
        syncView.classList.remove('active');
        syncView.style.display = 'none';
      }

      const analyticsView = document.getElementById('analyticsDashboardView');
      if (analyticsView) {
        analyticsView.classList.add('active');
        analyticsView.style.display = 'flex';
      }

      const mc = document.querySelector('.yt-main-content');
      if (mc) mc.scrollTop = 0;

      if (pushHistory) {
        history.pushState({ view: 'analytics' }, '', '?tab=analytics');
      }

      await loadAnalyticsData();
    }

    async function loadAnalyticsData() {
      try {
        const url = currentSelectedBatch ? `/api/analytics/summary?channel_id=${currentSelectedBatch}` : '/api/analytics/summary';
        const res = await fetch(url);
        const data = await res.json();
        if (data && data.status === 'success') {
          renderAnalyticsUI(data);
        }
      } catch (e) {
        console.warn('Error loading analytics:', e);
      }
    }

    function renderAnalyticsUI(data) {
      // 1. Exam Countdown & Pacing
      const cd = data.exam_countdown;
      if (cd) {
        const elTitle = document.getElementById('analyticsExamTitle');
        if (elTitle) elTitle.textContent = cd.exam_name;
        const elDays = document.getElementById('analyticsDaysLeftNum');
        if (elDays) elDays.textContent = cd.days_left;
        const elNav = document.getElementById('examCountdownDaysLabel');
        if (elNav) elNav.textContent = `${cd.exam_name.split(' ')[0]}: ${cd.days_left}d Left`;

        const elPacing = document.getElementById('analyticsPacingStatement');
        if (elPacing) {
          elPacing.innerHTML = `
            <strong>Aapka Target:</strong> Roz <strong>${cd.required_daily_pace} Lectures</strong> dekhoge toh exam se 10 din pehle pura syllabus finish ho jayega!
            <br><span style="font-size: 12px; color: var(--yt-text-secondary); margin-top: 4px; display: inline-block;">
              Total: ${cd.total_lectures} lectures • Watched: ${cd.watched_lectures} (${cd.overall_completion_percentage}%) • Remaining: ${cd.unwatched_lectures}
            </span>
          `;
        }

        const statTotal = document.getElementById('statTotalLibFiles');
        if (statTotal) statTotal.textContent = `${allItems.length} files`;
        const statWatched = document.getElementById('statWatchedLectures');
        if (statWatched) statWatched.textContent = `${cd.watched_lectures} / ${cd.total_lectures}`;
      }

      // 2. Daily Goal
      const dg = data.daily_goal;
      if (dg) {
        const elGoalLbl = document.getElementById('goalProgressLabel');
        const unit = dg.type === 'minutes' ? 'mins' : 'lectures';
        if (elGoalLbl) elGoalLbl.textContent = `Today: ${dg.current} / ${dg.target} ${unit}`;

        const elGoalPct = document.getElementById('goalProgressPercent');
        if (elGoalPct) elGoalPct.textContent = `${dg.percentage}%`;

        const elGoalFill = document.getElementById('goalProgressBarFill');
        if (elGoalFill) elGoalFill.style.width = `${dg.percentage}%`;

        const elBadge = document.getElementById('goalCelebrationBadge');
        if (elBadge) elBadge.style.display = dg.achieved ? 'block' : 'none';

        const statMin = document.getElementById('statTodayMinutes');
        if (statMin) statMin.textContent = `${dg.today_minutes} mins`;
      }

      // 3. Subject Progress Bars
      const subjCont = document.getElementById('subjectProgressBarsContainer');
      if (subjCont && data.subjects) {
        subjCont.innerHTML = data.subjects.map(s => `
          <div>
            <div style="display: flex; justify-content: space-between; margin-bottom: 6px; font-size: 13px;">
              <span style="font-weight: 600; color: #fff;">${escapeHtml(s.subject)}</span>
              <span style="color: #38bdf8; font-weight: 700;">${s.completion_percentage}% <span style="font-size: 11px; color: var(--yt-text-secondary); font-weight: 400;">(${s.watched_items}/${s.total_items})</span></span>
            </div>
            <div style="height: 8px; background: rgba(255,255,255,0.08); border-radius: 8px; overflow: hidden;">
              <div style="height: 100%; width: ${s.completion_percentage}%; background: linear-gradient(90deg, #38bdf8, #818cf8); border-radius: 8px; transition: width 0.4s;"></div>
            </div>
          </div>
        `).join('');
      }

      // 4. Weekly Activity Bars
      const weekCont = document.getElementById('weeklyActivityChartContainer');
      if (weekCont && data.weekly_activity) {
        const maxMins = Math.max(60, ...data.weekly_activity.map(d => d.minutes));
        weekCont.innerHTML = data.weekly_activity.map(d => {
          const heightPct = Math.round((d.minutes / maxMins) * 100);
          return `
            <div style="flex: 1; display: flex; flex-direction: column; align-items: center; height: 100%; justify-content: flex-end;">
              <span style="font-size: 10px; color: #a1a1aa; margin-bottom: 4px;">${d.minutes > 0 ? d.minutes + 'm' : ''}</span>
              <div style="width: 100%; max-width: 28px; height: ${Math.max(6, heightPct)}%; background: ${d.minutes > 0 ? 'linear-gradient(180deg, #38bdf8, #2563eb)' : 'rgba(255,255,255,0.06)'}; border-radius: 4px 4px 0 0;"></div>
              <span style="font-size: 11px; color: #94a3b8; font-weight: 600; margin-top: 6px;">${d.day}</span>
            </div>
          `;
        }).join('');
      }
    }

    // Modals for Goal & Exam
    function openTargetExamModal() {
      document.getElementById('targetExamModal')?.classList.add('open');
    }
    function closeTargetExamModal() {
      document.getElementById('targetExamModal')?.classList.remove('open');
    }
    async function saveTargetExamDetails() {
      const name = document.getElementById('inputTargetExamName')?.value || 'SSC CGL Tier-1';
      const dt = document.getElementById('inputTargetExamDate')?.value || '2027-07-15';
      try {
        await fetch('/api/analytics/target_exam', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ exam_name: name, exam_date: dt })
        });
        closeTargetExamModal();
        showShortcutToast('✅ Target Exam Updated!');
        loadAnalyticsData();
      } catch (e) {}
    }

    function openGoalEditModal() {
      document.getElementById('goalEditModal')?.classList.add('open');
    }
    function closeGoalEditModal() {
      document.getElementById('goalEditModal')?.classList.remove('open');
    }
    function updateGoalUnitLabel() {
      const type = document.getElementById('selectGoalType')?.value;
      const lbl = document.getElementById('lblGoalTarget');
      if (lbl) {
        lbl.textContent = type === 'minutes' ? 'Target Minutes (e.g. 120 = 2 hours):' : 'Target Lectures to complete today (e.g. 3):';
      }
    }
    async function saveDailyGoalSetting() {
      const type = document.getElementById('selectGoalType')?.value || 'minutes';
      const val = parseInt(document.getElementById('inputGoalTargetVal')?.value || '120', 10);
      try {
        await fetch('/api/analytics/goal', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ goal_type: type, target_value: val })
        });
        closeGoalEditModal();
        showShortcutToast('✅ Daily Study Goal Saved!');
        loadAnalyticsData();
      } catch (e) {}
    }

    // ==========================================
    // 18. MULTI-DEVICE GUEST STUDY PASSES
    // ==========================================
    let isGuestModeActive = false;

    function openStudyPassModal() {
      document.getElementById('studyPassModal')?.classList.add('open');
      loadActiveStudyPasses();
    }
    function closeStudyPassModal() {
      document.getElementById('studyPassModal')?.classList.remove('open');
    }

    async function generateNewStudyPass() {
      const label = document.getElementById('passLabelInput')?.value.trim() || 'Student Guest Pass';
      const duration = parseInt(document.getElementById('passDurationSelect')?.value || '168', 10);

      try {
        const res = await fetch('/api/study_pass/create', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ label: label, duration_hours: duration })
        });
        const data = await res.json();
        if (data.status === 'success') {
          const fullLink = `${window.location.origin}${data.pass_url}`;
          document.getElementById('passGeneratedLinkText').value = fullLink;
          document.getElementById('passGeneratedResultBox').style.display = 'block';
          showShortcutToast('✅ Guest Study Pass Generated!');
          loadActiveStudyPasses();
        }
      } catch (e) {
        alert('Failed to generate pass: ' + e);
      }
    }

    function copyGeneratedPassLink() {
      const input = document.getElementById('passGeneratedLinkText');
      if (!input) return;
      navigator.clipboard.writeText(input.value).then(() => {
        showShortcutToast('📋 Link copied to clipboard!');
      }).catch(() => {
        input.select();
        document.execCommand('copy');
        showShortcutToast('📋 Link copied!');
      });
    }

    async function loadActiveStudyPasses() {
      const cont = document.getElementById('activePassesListContainer');
      if (!cont) return;
      try {
        const res = await fetch('/api/study_pass/list');
        const data = await res.json();
        if (data.status === 'success' && data.passes) {
          if (data.passes.length === 0) {
            cont.innerHTML = '<div style="text-align: center; padding: 20px; color: var(--yt-text-secondary); font-size: 12px;">No passes created yet.</div>';
            return;
          }
          cont.innerHTML = data.passes.map(p => `
            <div style="background: rgba(255,255,255,0.03); border: 1px solid rgba(255,255,255,0.06); border-radius: 8px; padding: 10px 12px; display: flex; align-items: center; justify-content: space-between;">
              <div>
                <div style="font-size: 13px; font-weight: 700; color: #fff;">${escapeHtml(p.label)}</div>
                <div style="font-size: 11px; color: var(--yt-text-secondary); margin-top: 2px;">
                  Status: ${p.is_active ? '<span style="color: #10b981; font-weight: 700;">🟢 Active</span>' : '<span style="color: #ef4444;">Expired / Revoked</span>'} • Expires: ${escapeHtml(p.expires_at ? p.expires_at.split('T')[0] : '')}
                </div>
              </div>
              <div style="display: flex; gap: 6px;">
                <button class="yt-action-pill" onclick="navigator.clipboard.writeText('${window.location.origin}${p.pass_url}'); showShortcutToast('📋 Link copied!');" style="font-size: 11px; padding: 3px 8px;">
                  Copy
                </button>
                ${p.is_active ? `
                  <button class="yt-action-pill" onclick="revokePass('${p.token}')" style="font-size: 11px; padding: 3px 8px; background: rgba(239,68,68,0.2); color: #f87171;">
                    Revoke
                  </button>
                ` : ''}
              </div>
            </div>
          `).join('');
        }
      } catch (e) {
        cont.innerHTML = '<div style="padding: 10px; color: #ef4444;">Error loading passes.</div>';
      }
    }

    async function revokePass(token) {
      if (!confirm('Revoke this guest pass immediately?')) return;
      try {
        await fetch(`/api/study_pass/revoke/${token}`, { method: 'POST' });
        showShortcutToast('Pass revoked');
        loadActiveStudyPasses();
      } catch (e) {}
    }

    async function checkGuestPassMode() {
      const urlParams = new URLSearchParams(window.location.search);
      const passToken = urlParams.get('pass') || localStorage.getItem('study_guest_pass');
      if (!passToken) return;

      try {
        const res = await fetch(`/api/study_pass/verify/${passToken}`);
        const data = await res.json();
        if (data.valid) {
          isGuestModeActive = true;
          localStorage.setItem('study_guest_pass', passToken);

          // Hide Admin elements from guest
          const vaultBtn = document.querySelector('.yt-vault-btn');
          if (vaultBtn) vaultBtn.style.display = 'none';
          const navVault = Array.from(document.querySelectorAll('.yt-sidebar .yt-nav-item')).find(el => el.textContent.includes('Cloud Vault'));
          if (navVault) navVault.style.display = 'none';
          const navTg = Array.from(document.querySelectorAll('.yt-sidebar .yt-nav-item')).find(el => el.textContent.includes('Telegram Account'));
          if (navTg) navTg.style.display = 'none';
          const tabVaultMobile = document.getElementById('tabVaultMobile');
          if (tabVaultMobile) tabVaultMobile.style.display = 'none';
          const btnStudyPass = document.getElementById('btnOpenStudyPassTop');
          if (btnStudyPass) btnStudyPass.style.display = 'none';
          const btnSyncAll = document.querySelector('.yt-sync-btn');
          if (btnSyncAll) btnSyncAll.style.display = 'none';
          const navUser = document.getElementById('navUserAvatar');
          if (navUser) {
            navUser.textContent = 'G';
            navUser.title = `Guest Student: ${data.label}`;
            navUser.onclick = () => alert(`🎓 Guest Study Pass Active\\nLabel: ${data.label}\\nExpires: ${data.expires_at}`);
          }

          // Top Guest Banner
          const banner = document.createElement('div');
          banner.style.cssText = 'background: linear-gradient(90deg, #6366f1, #9333ea); color: #fff; font-size: 12px; font-weight: 700; text-align: center; padding: 6px;';
          banner.innerHTML = `🎓 Guest Study Pass Active (${escapeHtml(data.label)}) • Full Video & PDF Access Granted`;
          document.body.insertBefore(banner, document.body.firstChild);
        } else {
          localStorage.removeItem('study_guest_pass');
        }
      } catch (e) {}
    }
"""

assert js_end_marker in content, "js_end_marker not found"
content = content.replace(js_end_marker, new_functions_block + js_end_marker, 1)

# Now update triggerManualSyncFromUI to pass currentSelectedBatch
sync_trigger_target = """        const res = await fetch('/api/sync/trigger', { method: 'POST' });"""
sync_trigger_replacement = """        const url = currentSelectedBatch ? `/api/sync/trigger?channel_id=${currentSelectedBatch}` : '/api/sync/trigger';
        const res = await fetch(url, { method: 'POST' });"""

assert sync_trigger_target in content, "sync_trigger_target not found"
content = content.replace(sync_trigger_target, sync_trigger_replacement, 1)

# Now update loadCatalog to pass currentSelectedBatch
catalog_target = """        const res = await fetch('/api/items');"""
catalog_replacement = """        const url = currentSelectedBatch ? `/api/items?channel_id=${currentSelectedBatch}` : '/api/items';
        const res = await fetch(url);"""

assert catalog_target in content, "catalog_target not found"
content = content.replace(catalog_target, catalog_replacement, 1)

# Write patched content back
Path("web/templates/index.html").write_text(content, encoding="utf-8")
print("Successfully patched web/templates/index.html with all requested features!")
