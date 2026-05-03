const screenOrder = ["intro", "test", "level", "topic", "recommendations", "reader", "home", "module"];
const ARTICLE_GENERATION_POLL_INTERVAL_MS = 1500;

const state = {
  levels: [],
  topics: [],
  placementQuestions: [],
  placementAnswers: [],
  placementSessionId: null,
  placementTotal: 0,
  placementPending: false,
  placementResult: null,
  currentQuestionIndex: 0,
  currentPlacementQuestion: null,
  selectedLevel: null,
  selectedTopic: "",
  recommendations: [],
  currentArticleId: null,
  currentExercises: [],
  currentScreen: "intro",
  articleGenerationJobId: null,
  articleGenerationMaxWaitMs: 30 * 60 * 1000,
};

const elements = {
  screens: document.querySelectorAll("[data-screen]"),
  providerStatus: document.getElementById("provider-status"),
  startButton: document.getElementById("start-button"),
  testCounter: document.getElementById("test-counter"),
  testProgressBar: document.getElementById("test-progress-bar"),
  testWord: document.getElementById("test-word"),
  testOptions: document.getElementById("test-options"),
  placementLevel: document.getElementById("placement-level"),
  placementScore: document.getElementById("placement-score"),
  placementMessage: document.getElementById("placement-message"),
  retestButton: document.getElementById("retest-button"),
  levelGrid: document.getElementById("level-grid"),
  topicGrid: document.getElementById("topic-grid"),
  levelNextButton: document.getElementById("level-next-button"),
  topicNextButton: document.getElementById("topic-next-button"),
  cards: document.getElementById("article-cards"),
  recommendationCaption: document.getElementById("recommendation-caption"),
  readerLevel: document.getElementById("reader-level"),
  readerTitle: document.getElementById("reader-title"),
  readerTopics: document.getElementById("reader-topics"),
  readerSummary: document.getElementById("reader-summary"),
  readerBody: document.getElementById("reader-body"),
  lookupEntry: document.getElementById("lookup-entry"),
  lookupPanel: document.getElementById("lookup-panel"),
  lookupInput: document.getElementById("lookup-input"),
  lookupFeedback: document.getElementById("lookup-feedback"),
  lookupResults: document.getElementById("lookup-results"),
  favoriteButton: document.getElementById("favorite-button"),
  readLaterButton: document.getElementById("read-later-button"),
  finishReadingButton: document.getElementById("finish-reading-button"),
  homeButtons: document.querySelectorAll("[data-home-action]"),
  moduleBackButton: document.getElementById("module-back-button"),
  moduleKicker: document.getElementById("module-kicker"),
  moduleTitle: document.getElementById("module-title"),
  moduleSubtitle: document.getElementById("module-subtitle"),
  moduleContent: document.getElementById("module-content"),
  placementLoadingModal: document.getElementById("placement-loading-modal"),
  placementLoadingTitle: document.getElementById("placement-loading-title"),
  placementLoadingMessage: document.getElementById("placement-loading-message"),
  articleGenerationModal: document.getElementById("article-generation-modal"),
  articleGenerationTitle: document.getElementById("article-generation-title"),
  articleGenerationMessage: document.getElementById("article-generation-message"),
  articleGenerationDetail: document.getElementById("article-generation-detail"),
  articleGenerationProgressBar: document.getElementById("article-generation-progress-bar"),
};

async function init() {
  bindStaticEvents();

  try {
    const metaResponse = await fetch("/api/meta");
    const meta = await metaResponse.json();

    state.levels = meta.levels;
    state.topics = [{ value: "", label: "全部主题" }, ...meta.topics];
    state.selectedLevel = meta.defaultLevel;
    if (meta.articleGeneration?.backgroundMaxSeconds) {
      state.articleGenerationMaxWaitMs = Number(meta.articleGeneration.backgroundMaxSeconds) * 1000;
    }

    elements.providerStatus.textContent = meta.provider.message || "推荐服务已连接。";

    renderLevelButtons();
    renderTopicButtons();
    renderPlacementResult();
    elements.startButton.disabled = false;
  } catch (error) {
    elements.providerStatus.textContent = "推荐服务暂时不可用。";
    elements.startButton.disabled = true;
  }
}

function bindStaticEvents() {
  elements.startButton.addEventListener("click", startPlacementTest);
  elements.levelNextButton.addEventListener("click", () => showScreen("topic"));
  elements.topicNextButton.addEventListener("click", async () => {
    showScreen("recommendations");
    await loadRecommendations();
  });
  elements.retestButton.addEventListener("click", startPlacementTest);
  elements.lookupEntry.addEventListener("click", toggleLookupPanel);
  elements.lookupPanel.addEventListener("submit", handleLookupSubmit);
  elements.favoriteButton.addEventListener("click", () => toggleReadingStatus("favorite", elements.favoriteButton));
  elements.readLaterButton.addEventListener("click", () => toggleReadingStatus("readLater", elements.readLaterButton));
  elements.finishReadingButton.addEventListener("click", completeReading);
  elements.moduleBackButton.addEventListener("click", () => showScreen("home"));

  for (const button of elements.homeButtons) {
    button.addEventListener("click", () => handleHomeAction(button.dataset.homeAction));
  }

  for (const button of document.querySelectorAll("[data-action='back']")) {
    button.addEventListener("click", goBack);
  }
}

function showScreen(screenName) {
  state.currentScreen = screenName;

  for (const screen of elements.screens) {
    screen.classList.toggle("is-active", screen.dataset.screen === screenName);
  }

  window.scrollTo(0, 0);
}

function toggleLookupPanel() {
  const shouldOpen = elements.lookupPanel.hidden;
  elements.lookupPanel.hidden = !shouldOpen;
  elements.lookupEntry.setAttribute("aria-expanded", String(shouldOpen));

  if (shouldOpen) {
    elements.lookupInput.focus();
  }
}

async function handleLookupSubmit(event) {
  event.preventDefault();
  const word = elements.lookupInput.value.trim();
  if (!word) {
    elements.lookupFeedback.textContent = "请输入要查询的单词";
    elements.lookupResults.innerHTML = "";
    return;
  }

  elements.lookupFeedback.textContent = "正在查询…";
  elements.lookupResults.innerHTML = "";

  try {
    const response = await fetch(`/api/dictionary?word=${encodeURIComponent(word)}`);
    const payload = await response.json();

    if (!response.ok) {
      elements.lookupFeedback.textContent = payload.error || "词典服务暂时不可用";
      return;
    }

    renderDictionaryResult(payload);
  } catch (error) {
    elements.lookupFeedback.textContent = "词典服务暂时不可用";
  }
}

function toggleSaveAction(button) {
  const isPressed = button.getAttribute("aria-pressed") === "true";
  button.setAttribute("aria-pressed", String(!isPressed));
  return !isPressed;
}

async function toggleReadingStatus(statusKey, button) {
  const nextValue = toggleSaveAction(button);
  if (!state.currentArticleId) {
    return;
  }

  try {
    await fetch("/api/reading-status", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        articleId: state.currentArticleId,
        [statusKey]: nextValue,
      }),
    });
  } catch (error) {
    button.setAttribute("aria-pressed", String(!nextValue));
  }
}

async function handleHomeAction(action) {
  if (action === "next") {
    startNewReadingFlow();
    return;
  }

  await openModule(action);
}

function startNewReadingFlow() {
  state.recommendations = [];
  state.currentArticleId = null;
  elements.cards.innerHTML = "";
  elements.recommendationCaption.textContent = "";
  showScreen("level");
}

async function openModule(action) {
  const configs = {
    history: {
      kicker: "Reading History",
      title: "阅读历史",
      subtitle: "阅读历史、收藏、稍后阅读",
      endpoint: "/api/reading-history",
      renderer: renderReadingHistory,
    },
    vocabulary: {
      kicker: "Vocabulary Book",
      title: "生词本",
      subtitle: "阅读中查询过的单词",
      endpoint: "/api/vocabulary",
      renderer: renderVocabularyBook,
    },
    analysis: {
      kicker: "AI Vocabulary Analysis",
      title: "AI词汇分析",
      subtitle: "基于生词本生成的词汇分析",
      endpoint: "/api/vocabulary-analysis",
      renderer: renderVocabularyAnalysis,
    },
    exercise: {
      kicker: "Vocabulary Practice",
      title: "词汇练习",
      subtitle: "从生词本抽取最多十个单词",
      endpoint: "/api/vocabulary-exercise",
      renderer: renderVocabularyExercise,
    },
  };
  const config = configs[action];
  if (!config) {
    return;
  }

  elements.moduleKicker.textContent = config.kicker;
  elements.moduleTitle.textContent = config.title;
  elements.moduleSubtitle.textContent = config.subtitle;
  elements.moduleContent.innerHTML = '<div class="empty-state">正在加载…</div>';
  showScreen("module");

  try {
    const response = await fetch(config.endpoint);
    const payload = await response.json();
    config.renderer(payload.items || payload);
  } catch (error) {
    elements.moduleContent.innerHTML = '<div class="empty-state">暂时无法加载数据。</div>';
  }
}

function renderReadingHistory(payload) {
  const groups = [
    {
      title: "阅读历史",
      empty: "还没有完成阅读的文章。",
      items: payload.history || [],
      dateField: "lastCompletedAt",
      meta: (item) => `已读 ${item.readCount} 次 · ${item.readingMinutes} 分钟`,
    },
    {
      title: "收藏",
      empty: "还没有收藏文章。",
      items: payload.favorites || [],
      dateField: "favoriteUpdatedAt",
      meta: (item) => `${item.readingMinutes} 分钟 · ${escapeHTML((item.topicLabels || []).join(" / "))}`,
    },
    {
      title: "稍后阅读",
      empty: "还没有稍后阅读的文章。",
      items: payload.readLater || [],
      dateField: "readLaterUpdatedAt",
      meta: (item) => `${item.readingMinutes} 分钟 · ${escapeHTML((item.topicLabels || []).join(" / "))}`,
    },
  ];

  if (groups.every((group) => group.items.length === 0)) {
    elements.moduleContent.innerHTML = '<div class="empty-state">还没有阅读记录、收藏或稍后阅读。</div>';
    return;
  }

  elements.moduleContent.innerHTML = groups
    .map((group) => renderReadingGroup(group))
    .join("");
}

function renderReadingGroup(group) {
  const cards = group.items.length
    ? group.items
        .map(
          (item) => `
            <article class="module-card">
              <div class="card-topline">
                <span>${escapeHTML(item.levelLabel || item.level)}</span>
                <span>${formatDate(item[group.dateField])}</span>
              </div>
              <h3>${escapeHTML(item.title)}</h3>
              <p>${escapeHTML((item.topicLabels || []).join(" / "))}</p>
              <small>${group.meta(item)}</small>
            </article>
          `,
        )
        .join("")
    : `<div class="empty-state compact-empty">${group.empty}</div>`;

  return `
    <section class="reading-group">
      <h3>${group.title}</h3>
      <div class="reading-group-grid">${cards}</div>
    </section>
  `;
}

function renderVocabularyBook(items) {
  if (items.length === 0) {
    elements.moduleContent.innerHTML = '<div class="empty-state">还没有查询过生词。</div>';
    return;
  }

  elements.moduleContent.innerHTML = items
    .map(
      (item) => `
        <article class="module-card vocabulary-card">
          <div class="card-topline">
            <span>${escapeHTML(item.phonetic || "no phonetic")}</span>
            <span>查询 ${item.queryCount} 次</span>
          </div>
          <h3>${escapeHTML(item.word)}</h3>
          <p>${escapeHTML((item.translations || []).join("、") || item.definition || "暂无释义")}</p>
          <small>${escapeHTML((item.partsOfSpeech || []).join(", ") || "unknown")} · ${formatDate(item.lastQueriedAt)}</small>
        </article>
      `,
    )
    .join("");
}

function renderVocabularyAnalysis(items) {
  if (items.length === 0) {
    elements.moduleContent.innerHTML = '<div class="empty-state">生词本为空，暂时没有分析。</div>';
    return;
  }

  elements.moduleContent.innerHTML = items
    .map(
      (item) => `
        <article class="module-card analysis-card">
          <div class="card-topline">
            <span>${escapeHTML(item.difficulty)}</span>
            <span>${escapeHTML(item.wordType)}</span>
          </div>
          <h3>${escapeHTML(item.word)}</h3>
          <p>${escapeHTML(item.translation)}</p>
          <p>${escapeHTML(item.scenario)}</p>
          <small>${escapeHTML(item.advice)}</small>
        </article>
      `,
    )
    .join("");
}

function renderVocabularyExercise(items) {
  state.currentExercises = items;

  if (items.length === 0) {
    elements.moduleContent.innerHTML = '<div class="empty-state">生词数量不足，先在阅读中查几个词。</div>';
    return;
  }

  elements.moduleContent.innerHTML = items
    .map(
      (item, exerciseIndex) => `
        <article class="module-card exercise-card">
          <div class="card-topline">
            <span>${exerciseIndex + 1} / ${items.length}</span>
            <span>${escapeHTML(item.word)}</span>
          </div>
          <h3>${escapeHTML(item.question)}</h3>
          <div class="exercise-options">
            ${item.options
              .map(
                (option, optionIndex) => `
                  <button type="button" data-exercise-index="${exerciseIndex}" data-option-index="${optionIndex}">
                    ${escapeHTML(option)}
                  </button>
                `,
              )
              .join("")}
          </div>
        </article>
      `,
    )
    .join("");

  for (const button of elements.moduleContent.querySelectorAll("[data-exercise-index]")) {
    button.addEventListener("click", () => checkExerciseOption(button));
  }
}

function checkExerciseOption(button) {
  const exercise = state.currentExercises[Number(button.dataset.exerciseIndex)];
  const option = exercise?.options?.[Number(button.dataset.optionIndex)];
  if (!exercise || !option) {
    return;
  }

  const parent = button.closest(".exercise-options");
  for (const optionButton of parent.querySelectorAll("button")) {
    optionButton.disabled = true;
    const currentOption = exercise.options[Number(optionButton.dataset.optionIndex)];
    optionButton.classList.toggle("is-correct", currentOption === exercise.answer);
  }
  button.classList.toggle("is-wrong", option !== exercise.answer);
}

function formatDate(value) {
  if (!value) {
    return "";
  }

  try {
    return new Intl.DateTimeFormat("zh-CN", {
      month: "short",
      day: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    }).format(new Date(value));
  } catch (error) {
    return value;
  }
}

function renderDictionaryResult(payload) {
  if (!payload.found) {
    elements.lookupFeedback.textContent = `没有找到 "${payload.word}" 的词条`;
    elements.lookupResults.innerHTML = "";
    return;
  }

  const translations = payload.translations?.length
    ? `<div class="translation-row">${payload.translations
        .map((translation) => `<span>${escapeHTML(translation)}</span>`)
        .join("")}</div>`
    : "";

  const meanings = (payload.meanings || [])
    .map((meaning) => {
      const definitions = (meaning.definitions || [])
        .map((definition) => {
          const examples = (definition.examples || [])
            .map((example) => `<em>${escapeHTML(example)}</em>`)
            .join("");
          return `
            <li>
              <span>${escapeHTML(definition.definition)}</span>
              ${examples}
            </li>
          `;
        })
        .join("");

      return `
        <section class="lookup-meaning">
          <h4>${escapeHTML(meaning.partOfSpeech)}</h4>
          <ol>${definitions}</ol>
        </section>
      `;
    })
    .join("");

  elements.lookupFeedback.textContent = "查询完成";
  elements.lookupResults.innerHTML = `
    <div class="lookup-word">
      <strong>${escapeHTML(payload.word)}</strong>
      ${payload.phonetic ? `<span>${escapeHTML(payload.phonetic)}</span>` : ""}
    </div>
    ${translations}
    ${meanings}
    <a class="lookup-source" href="${escapeAttribute(payload.source?.url || "https://freedictionaryapi.com/")}" target="_blank" rel="noreferrer">
      FreeDictionaryAPI / Wiktionary
    </a>
  `;
}

function escapeHTML(value) {
  return String(value || "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function escapeAttribute(value) {
  return escapeHTML(value).replaceAll("`", "&#096;");
}

function goBack() {
  const currentIndex = screenOrder.indexOf(state.currentScreen);
  const previousScreen = screenOrder[Math.max(0, currentIndex - 1)];
  showScreen(previousScreen);
}

async function startPlacementTest() {
  resetPlacementTest();
  showScreen("test");
  renderTestLoading();
  showPlacementLoadingModal({
    title: "正在准备单词数据",
    message: "系统正在一次性生成全部等级词汇和选项，完成后即可连续作答。",
  });

  try {
    const response = await fetch("/api/placement-test/start", {
      method: "POST",
    });
    const payload = await response.json();

    if (!response.ok) {
      throw new Error(payload.error || "无法开始测试");
    }

    state.placementSessionId = payload.sessionId;
    state.placementTotal = payload.total || 0;
    state.currentQuestionIndex = Math.max(0, (payload.current || 1) - 1);
    state.currentPlacementQuestion = payload.question || null;
    hidePlacementLoadingModal();
    renderTestQuestion();
  } catch (error) {
    hidePlacementLoadingModal();
    renderTestError("暂时无法生成测试题，请稍后再试。");
  }
}

function resetPlacementTest() {
  state.currentQuestionIndex = 0;
  state.placementAnswers = [];
  state.placementSessionId = null;
  state.placementTotal = 0;
  state.placementPending = false;
  state.currentPlacementQuestion = null;
  hidePlacementLoadingModal();
  renderTestQuestion();
}

function renderTestLoading() {
  elements.testOptions.setAttribute("aria-busy", "true");
  elements.testCounter.textContent = "准备中";
  elements.testProgressBar.style.width = "0%";
  elements.testWord.textContent = "Preparing";
  elements.testOptions.innerHTML = '<div class="empty-state">正在准备单词数据…</div>';
}

function renderTestError(message) {
  elements.testOptions.removeAttribute("aria-busy");
  hidePlacementLoadingModal();
  elements.testCounter.textContent = "未开始";
  elements.testProgressBar.style.width = "0%";
  elements.testWord.textContent = "No Test";
  elements.testOptions.innerHTML = `<div class="empty-state">${escapeHTML(message)}</div>`;
}

function renderTestQuestion() {
  const question = state.currentPlacementQuestion;
  const total = state.placementTotal;
  elements.testOptions.removeAttribute("aria-busy");
  hidePlacementLoadingModal();

  if (!question) {
    elements.testCounter.textContent = "0 / 0";
    elements.testProgressBar.style.width = "0%";
    elements.testWord.textContent = "No Test";
    elements.testOptions.innerHTML = '<div class="empty-state">暂无测试题。</div>';
    return;
  }

  const current = state.currentQuestionIndex + 1;
  elements.testCounter.textContent = `${current} / ${total}`;
  elements.testProgressBar.style.width = total ? `${((current - 1) / total) * 100}%` : "0%";
  elements.testWord.textContent = question.word;
  elements.testOptions.innerHTML = question.options
    .map(
      (option, optionIndex) => `
        <button class="answer-button" type="button" data-option-index="${optionIndex}">
          ${escapeHTML(option)}
        </button>
      `,
    )
    .join("");

  for (const button of elements.testOptions.querySelectorAll("[data-option-index]")) {
    button.addEventListener("click", async () => {
      const option = question.options[Number(button.dataset.optionIndex)];
      await answerQuestion(option);
    });
  }
}

async function answerQuestion(selectedOption) {
  const question = state.currentPlacementQuestion;
  if (!question || !state.placementSessionId || state.placementPending) {
    return;
  }

  state.placementPending = true;
  state.placementAnswers.push({
    id: question.id,
    selectedOption,
  });

  renderAnswerWaiting(selectedOption);

  try {
    const response = await fetch("/api/placement-test/answer", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        sessionId: state.placementSessionId,
        questionId: question.id,
        selectedOption,
      }),
    });
    const payload = await response.json();

    if (!response.ok) {
      throw new Error(payload.error || "提交失败");
    }

    if (payload.done) {
      elements.testProgressBar.style.width = "100%";
      state.placementResult = payload.result;
      state.selectedLevel =
        state.placementResult.recommendedReadingLevel ||
        state.placementResult.recommendedLevel ||
        state.selectedLevel;
      state.placementPending = false;
      hidePlacementLoadingModal();
      renderPlacementResult();
      renderLevelButtons();
      showScreen("level");
      return;
    }

    state.placementSessionId = payload.sessionId;
    state.placementTotal = payload.total || state.placementTotal;
    state.currentQuestionIndex = Math.max(0, (payload.current || state.currentQuestionIndex + 2) - 1);
    state.currentPlacementQuestion = payload.question || null;
    state.placementPending = false;
    hidePlacementLoadingModal();
    renderTestQuestion();
  } catch (error) {
    state.placementPending = false;
    hidePlacementLoadingModal();
    renderTestError("答案提交失败，请返回后重新开始测试。");
  }
}

function renderAnswerWaiting(selectedOption) {
  elements.testOptions.setAttribute("aria-busy", "true");

  for (const button of elements.testOptions.querySelectorAll("[data-option-index]")) {
    const question = state.currentPlacementQuestion;
    const option = question?.options?.[Number(button.dataset.optionIndex)];
    button.disabled = true;
    button.classList.toggle("is-pending", option === selectedOption);
  }
}

function showPlacementLoadingModal(options = {}) {
  if (!elements.placementLoadingModal) {
    return;
  }

  elements.placementLoadingTitle.textContent = options.title || "正在准备单词数据";
  elements.placementLoadingMessage.textContent = options.message || "系统正在准备本次测试所需的词汇和选项。";

  if (elements.placementLoadingModal.parentElement !== document.body) {
    document.body.appendChild(elements.placementLoadingModal);
  }

  elements.placementLoadingModal.hidden = false;
  applyPlacementModalPosition();
  document.body.classList.add("has-modal");
}

function hidePlacementLoadingModal() {
  if (!elements.placementLoadingModal) {
    return;
  }

  elements.placementLoadingModal.hidden = true;
  elements.placementLoadingModal.style.display = "none";
  document.body.classList.remove("has-modal");
}

function applyPlacementModalPosition() {
  const modal = elements.placementLoadingModal;
  const dialog = modal.querySelector(".loading-dialog");

  Object.assign(modal.style, {
    position: "fixed",
    top: "0",
    right: "0",
    bottom: "0",
    left: "0",
    zIndex: "9999",
    display: "flex",
    width: "100vw",
    height: "100vh",
    minHeight: "100dvh",
    alignItems: "center",
    justifyContent: "center",
    padding: "24px",
    background: "rgba(24, 32, 42, 0.38)",
    backdropFilter: "blur(8px)",
  });

  if (!dialog) {
    return;
  }

  Object.assign(dialog.style, {
    display: "grid",
    justifyItems: "center",
    alignItems: "center",
    width: "min(340px, 100%)",
    margin: "0",
    transform: "none",
    textAlign: "center",
  });
}

function renderPlacementResult() {
  if (!state.placementResult) {
    elements.placementLevel.textContent = "等待测试";
    elements.placementScore.textContent = "";
    elements.placementMessage.textContent = "完成单词测试后，这里会显示自动分级结果。";
    return;
  }

  const result = state.placementResult;
  elements.placementLevel.textContent = result.abilityLevelLabel || result.recommendedLevelLabel;
  elements.placementScore.textContent = result.abilityScore
    ? `${result.correct} / ${result.total} · ${result.abilityScore}`
    : `${result.correct} / ${result.total}`;
  elements.placementMessage.textContent = result.message;
}

function renderLevelButtons() {
  elements.levelGrid.innerHTML = state.levels
    .map(
      (level) => `
        <button
          class="choice-button ${state.selectedLevel === level.value ? "is-selected" : ""}"
          data-level="${level.value}"
          type="button"
        >
          <span>${level.value}</span>
          <strong>${level.label.replace(`${level.value} · `, "")}</strong>
        </button>
      `,
    )
    .join("");

  for (const button of elements.levelGrid.querySelectorAll("[data-level]")) {
    button.addEventListener("click", () => {
      state.selectedLevel = button.dataset.level;
      renderLevelButtons();
    });
  }
}

function renderTopicButtons() {
  elements.topicGrid.innerHTML = state.topics
    .map(
      (topic) => `
        <button
          class="choice-button topic-choice ${state.selectedTopic === topic.value ? "is-selected" : ""}"
          data-topic="${topic.value}"
          type="button"
        >
          ${topic.label}
        </button>
      `,
    )
    .join("");

  for (const button of elements.topicGrid.querySelectorAll("[data-topic]")) {
    button.addEventListener("click", () => {
      state.selectedTopic = button.dataset.topic;
      renderTopicButtons();
    });
  }
}

async function loadRecommendations() {
  elements.cards.innerHTML = '<div class="empty-state">LLM 正在后台生成文章…</div>';
  elements.recommendationCaption.textContent = `${buildCaption()} · 后台生成`;
  showArticleGenerationModal({
    status: "queued",
    stage: "queued",
    message: "文章生成任务已进入后台队列",
    progress: 0,
    current: 0,
    total: 1,
  });

  try {
    const response = await fetch("/api/recommendations", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        level: state.selectedLevel,
        topic: state.selectedTopic || null,
        limit: 1,
        async: true,
      }),
    });

    const payload = await response.json();
    if (!response.ok) {
      throw new Error(payload.error || "文章生成失败");
    }

    if (payload.jobId) {
      state.articleGenerationJobId = payload.jobId;
      renderArticleGenerationStatus(payload);
      await pollArticleGenerationJob(payload.jobId);
      return;
    }

    state.recommendations = payload.items || [];
    hideArticleGenerationModal();
    renderCards();
  } catch (error) {
    hideArticleGenerationModal();
    state.recommendations = [];
    elements.cards.innerHTML = `<div class="empty-state">${escapeHTML(error.message || "文章生成失败，请稍后再试。")}</div>`;
  }
}

async function pollArticleGenerationJob(jobId) {
  const startedAt = Date.now();
  while (true) {
    if (Date.now() - startedAt > state.articleGenerationMaxWaitMs) {
      throw new Error("文章生成等待时间过长，请稍后重试。");
    }

    await sleep(ARTICLE_GENERATION_POLL_INTERVAL_MS);
    const response = await fetch(`/api/article-generation-jobs/${encodeURIComponent(jobId)}`);
    const payload = await response.json();
    if (!response.ok) {
      throw new Error(payload.error || "无法读取文章生成进度");
    }

    renderArticleGenerationStatus(payload);

    if (payload.status === "succeeded") {
      state.recommendations = payload.items || [];
      hideArticleGenerationModal();
      renderCards();
      return;
    }

    if (payload.status === "failed") {
      throw new Error(payload.error || payload.message || "文章生成失败");
    }
  }
}

function sleep(ms) {
  return new Promise((resolve) => window.setTimeout(resolve, ms));
}

function showArticleGenerationModal(status) {
  if (!elements.articleGenerationModal) {
    return;
  }

  elements.articleGenerationModal.hidden = false;
  document.body.classList.add("has-modal");
  renderArticleGenerationStatus(status);
}

function hideArticleGenerationModal() {
  if (!elements.articleGenerationModal) {
    return;
  }

  elements.articleGenerationModal.hidden = true;
  document.body.classList.remove("has-modal");
}

function renderArticleGenerationStatus(status) {
  if (!elements.articleGenerationModal) {
    return;
  }

  const progress = Math.max(0, Math.min(100, Number(status.progress || 0)));
  const stageLabel = articleStageLabel(status.stage);
  elements.articleGenerationTitle.textContent = status.status === "succeeded" ? "文章生成完成" : "正在生成文章";
  elements.articleGenerationMessage.textContent = status.message || stageLabel;
  elements.articleGenerationDetail.textContent = buildArticleGenerationDetail(status, stageLabel);
  elements.articleGenerationProgressBar.style.width = `${progress}%`;
}

function articleStageLabel(stage) {
  const labels = {
    queued: "等待后台任务启动",
    starting: "连接 LLM",
    preparing: "准备生成",
    generating: "生成正文",
    planning: "生成长文蓝图",
    section: "生成分段正文",
    assembling: "合并正文",
    reviewing: "复核难度",
    completed: "生成完成",
    failed: "生成失败",
  };
  return labels[stage] || "生成中";
}

function buildArticleGenerationDetail(status, stageLabel) {
  if (status.stage === "section" && status.section && status.sections) {
    return `${stageLabel} · 第 ${status.section} / ${status.sections} 部分 · ${status.elapsedSeconds || 0}s`;
  }

  if (status.current !== undefined && status.total) {
    return `${stageLabel} · ${status.current} / ${status.total} · ${status.elapsedSeconds || 0}s`;
  }

  return `${stageLabel} · ${status.elapsedSeconds || 0}s`;
}

function renderCards() {
  if (state.recommendations.length === 0) {
    elements.cards.innerHTML = '<div class="empty-state">没有找到合适的文章。</div>';
    return;
  }

  elements.cards.innerHTML = state.recommendations
    .map(
      (article) => `
        <article class="article-card">
          <div class="card-topline">
            <span>${escapeHTML(article.levelLabel)}</span>
            <span>${escapeHTML(article.readingMinutes)} 分钟</span>
          </div>
          <h3>${escapeHTML(article.title)}</h3>
          <p>${escapeHTML(article.summary)}</p>
          <div class="tag-row">
            ${(article.topicLabels || []).map((topic) => `<span class="tag">${escapeHTML(topic)}</span>`).join("")}
          </div>
          <small class="article-reason">${escapeHTML(article.reason || "难度审查通过")}</small>
          <button class="secondary-action" type="button" data-article-id="${escapeAttribute(article.id)}">开始阅读</button>
        </article>
      `,
    )
    .join("");

  for (const button of elements.cards.querySelectorAll("[data-article-id]")) {
    button.addEventListener("click", async () => {
      try {
        await loadArticle(button.dataset.articleId);
        showScreen("reader");
      } catch (error) {
        elements.cards.innerHTML = `<div class="empty-state">${escapeHTML(error.message || "文章暂时不可用。")}</div>`;
      }
    });
  }
}

async function loadArticle(articleId) {
  const response = await fetch(`/api/articles/${articleId}`);
  const article = await response.json();
  if (!response.ok) {
    throw new Error(article.error || "文章暂时不可用");
  }

  state.currentArticleId = article.id;
  elements.lookupPanel.hidden = true;
  elements.lookupEntry.setAttribute("aria-expanded", "false");
  elements.lookupInput.value = "";
  elements.lookupFeedback.textContent = "输入英文单词后查询释义";
  elements.lookupResults.innerHTML = "";
  elements.favoriteButton.setAttribute("aria-pressed", "false");
  elements.readLaterButton.setAttribute("aria-pressed", "false");
  elements.readerLevel.textContent = `${article.levelLabel} · ${article.readingMinutes} 分钟阅读 · ${article.wordCount || ""} words`;
  elements.readerTitle.textContent = article.title;
  elements.readerSummary.textContent = article.summary;
  elements.readerTopics.innerHTML = (article.topicLabels || []).map((topic) => `<span class="tag">${escapeHTML(topic)}</span>`).join("");
  elements.readerBody.innerHTML = (article.body || []).map((paragraph) => `<p>${escapeHTML(paragraph)}</p>`).join("");
  elements.finishReadingButton.disabled = false;
  elements.finishReadingButton.textContent = "完成阅读";
}

async function completeReading() {
  if (!state.currentArticleId) {
    showScreen("home");
    return;
  }

  elements.finishReadingButton.disabled = true;
  elements.finishReadingButton.textContent = "正在保存…";

  try {
    await fetch("/api/reading-history", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        articleId: state.currentArticleId,
      }),
    });
  } finally {
    elements.finishReadingButton.disabled = false;
    elements.finishReadingButton.textContent = "完成阅读";
    showScreen("home");
  }
}

function buildCaption() {
  const levelLabel = state.levels.find((item) => item.value === state.selectedLevel)?.label || state.selectedLevel;
  const topicLabel = state.topics.find((item) => item.value === state.selectedTopic)?.label || "全部主题";
  return `${levelLabel} · ${topicLabel}`;
}

init();
