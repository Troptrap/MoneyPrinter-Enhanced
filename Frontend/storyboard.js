// Storyboard: script editabil -> scene -> clipuri per scena -> voce -> video.
// Contract API: vezi planul overhaul (sectiunile 3, 7, 10).
// Starea proiectului traieste in `project` si se salveaza automat in
// localStorage (browser), nu pe server. Serverul primeste proiectul
// doar explicit, inainte de voce/render, pentru ca backend-ul are
// nevoie de scene acolo. Candidatii de cautare NU se persista.

"use strict";

const $ = (id) => document.getElementById(id);

const PHOTO_COVERAGE_SECONDS = 4; // cat conteaza o poza la acoperire

let project = defaultProject();
let candidatesByScene = {}; // sceneId -> [candidati], doar in memorie
let triedKeywordSets = {}; // sceneId -> [[...], ...] pentru "avoid"
let saveTimer = null;
let pollTimer = null;
let lastProgressMessage = null;
let projectGeneration = 0; // creste la generare/impartire: cautarile vechi se abandoneaza

function defaultProject() {
	return {
		version: 1,
		subject: "",
		script: "",
		settings: {
			format: "portrait",
			subtitles_position: "2",
			voice: "en-US-AriaNeural",
			ttsengine: "microsoft",
			use_music: false,
			bg_song: null,
			bg_song_label: null,
			auto_mode: false,
		clip_enabled: true,
			auto_delay: 15,
			target_scene_seconds: 7,
			ai_model: "g4f",
			g4f_model: null,
			target_seconds: 60,
		},
		scenes: [],
		audio_path: null,
		subtitles_path: null,
		output_path: null,
	};
}

function escapeHtml(text) {
	return String(text == null ? "" : text)
		.replace(/&/g, "&amp;")
		.replace(/</g, "&lt;")
		.replace(/>/g, "&gt;")
		.replace(/"/g, "&quot;");
}

function setStatus(message, isError) {
	const el = $("status");
	el.textContent = message || "";
	el.classList.toggle("error", !!isError);
}

async function apiPost(path, body) {
	const response = await fetch(path, {
		method: "POST",
		headers: { "Content-Type": "application/json" },
		body: JSON.stringify(body),
	});
	let data = null;
	try {
		data = await response.json();
	} catch (e) {
		/* raspuns non-JSON */
	}
	if (!response.ok) {
		const error = new Error(
			(data && data.error) || "Cererea a eșuat (" + response.status + ")"
		);
		error.data = data;
		throw error;
	}
	return data;
}

// ---------- setari globale <-> proiect ----------

function currentVoice() {
	const engine = $("tts-engine").value;
	if (engine === "tiktok") return $("voice-tiktok").value;
	if (engine === "gemini") return $("voice-gemini").value;
	return $("voice-microsoft").value.trim();
}

async function playVoiceSample(button) {
	const engine = $("tts-engine").value;
	const voice = currentVoice();
	if (!voice) {
		setStatus("Alege mai întâi o voce.", true);
		return;
	}
	const text =
		$("voice-sample-text").value.trim() ||
		"Salut! Așa sună vocea aleasă pentru video.";
	button.disabled = true;
	setStatus("Generez mostra de voce (" + engine + " / " + voice + ")…");
	try {
		await apiPost("/generate-sample", {
			script: text,
			voice: voice,
			ttsengine: engine,
		});
		const player = $("voice-sample-player");
		player.src = "sample.mp3?cb=" + Date.now();
		player.classList.remove("hidden");
		await player.play();
		setStatus("Mostră generată: " + engine + " / " + voice + ".");
	} catch (error) {
		setStatus("Mostra de voce a eșuat: " + error.message, true);
	} finally {
		button.disabled = false;
	}
}

function pauseSeconds() {
	// Câmp gol sau invalid = implicitul de 1,5s; 0 explicit rămâne 0.
	const raw = $("pause-seconds").value.trim();
	if (raw === "") return 1.5;
	const value = Number(raw);
	if (Number.isNaN(value)) return 1.5;
	return Math.min(5, Math.max(0, value));
}

function collectSettings() {
	project.subject = $("subject").value;
	project.script = $("script").value;
	project.settings = Object.assign({}, project.settings, {
		format: $("format").value,
		subtitles_position: $("subtitles-position").value,
		voice: currentVoice(),
		ttsengine: $("tts-engine").value,
		use_music: $("use-music").checked,
		bg_song: $("bg-song").value || null,
		bg_song_label: $("song-label").dataset.label || null,
		auto_mode: $("auto-mode").checked,
		clip_enabled: $("clip-enabled").checked,
		auto_delay: Number($("auto-delay").value) || 15,
		target_scene_seconds: Number($("target-scene-seconds").value) || 7,
		pause_seconds: pauseSeconds(),
		ai_model: $("ai-model").value,
		g4f_model: $("g4f-model").value || null,
		target_seconds: Number($("target-seconds").value) || 60,
	});
}

function applySettings() {
	const s = project.settings || {};
	$("subject").value = project.subject || "";
	$("script").value = project.script || "";
	$("format").value = s.format || "portrait";
	$("subtitles-position").value = String(s.subtitles_position || "2");
	$("target-scene-seconds").value = s.target_scene_seconds || 7;
	$("pause-seconds").value = s.pause_seconds != null ? s.pause_seconds : 1.5;
	$("target-seconds").value = s.target_seconds || 60;
	$("ai-model").value = s.ai_model || "g4f";
	$("tts-engine").value = s.ttsengine || "microsoft";
	if (s.ttsengine === "tiktok" && s.voice) $("voice-tiktok").value = s.voice;
	if (s.ttsengine === "gemini" && s.voice) $("voice-gemini").value = s.voice;
	if ((!s.ttsengine || s.ttsengine === "microsoft") && s.voice) {
		$("voice-microsoft").value = s.voice;
	}
	$("use-music").checked = !!s.use_music;
	$("bg-song").value = s.bg_song || "";
	setSongLabel(s.bg_song_label || null);
	$("music-box").open = !!s.use_music;
	$("auto-mode").checked = !!s.auto_mode;
	$("clip-enabled").checked = s.clip_enabled !== false;
	$("auto-delay").value = String(s.auto_delay || 15);
	if (s.bg_song) {
		showSongPlayer($("song-player"), s.bg_song, false);
	}
	updateVoicePreview();
	updateEngineVisibility();
	updateAiModelVisibility();
	if (s.g4f_model) {
		// Se restaureaza dupa popularea dropdown-ului.
		pendingG4fModel = s.g4f_model;
	}
}

let pendingG4fModel = null;

function updateEngineVisibility() {
	const engine = $("tts-engine").value;
	$("voice-microsoft-wrap").classList.toggle("hidden", engine !== "microsoft");
	$("voice-tiktok-wrap").classList.toggle("hidden", engine !== "tiktok");
	$("voice-gemini-wrap").classList.toggle("hidden", engine !== "gemini");
}

function updateAiModelVisibility() {
	const isG4f = $("ai-model").value === "g4f";
	$("g4f-model-wrap").classList.toggle("hidden", !isG4f);
	if (isG4f && $("g4f-model").options.length === 0) {
		loadG4fModels();
	}
}

async function loadG4fModels() {
	try {
		const response = await fetch("/g4f-models");
		const models = await response.json();
		const select = $("g4f-model");
		select.innerHTML = "";
		(models || []).forEach((model) => {
			const option = document.createElement("option");
			option.value = model;
			option.textContent = model;
			select.appendChild(option);
		});
		if (pendingG4fModel && models.includes(pendingG4fModel)) {
			select.value = pendingG4fModel;
		}
		pendingG4fModel = null;
	} catch (e) {
		setStatus("Nu am putut încărca modelele g4f: " + e.message, true);
	}
}

function aiSelection() {
	return {
		aiModel: $("ai-model").value,
		g4fmodel: $("ai-model").value === "g4f" ? $("g4f-model").value || null : null,
	};
}

// ---------- salvare automata (localStorage) ----------

const PROJECT_STORAGE_KEY = "moneyprinter.storyboard.project.v1";

function scheduleSave() {
	collectSettings();
	clearTimeout(saveTimer);
	saveTimer = setTimeout(saveLocalProject, 800);
}

function saveLocalProject() {
	collectSettings();
	try {
		localStorage.setItem(PROJECT_STORAGE_KEY, JSON.stringify(project));
	} catch (e) {
		setStatus("Salvarea locală a proiectului a eșuat: " + e.message, true);
	}
}

// Doar inainte de voce/render: backend-ul citeste scenele de pe server.
// Intoarce false la esec: apelantul TREBUIE sa opreasca pasul, altfel
// vocea/renderul ar rula pe proiectul vechi ramas pe server.
async function saveProject() {
	saveLocalProject();
	try {
		await apiPost("/api/project", project);
		return true;
	} catch (e) {
		setStatus("Trimiterea proiectului pe server a eșuat: " + e.message, true);
		return false;
	}
}

function loadProject() {
	try {
		const raw = localStorage.getItem(PROJECT_STORAGE_KEY);
		if (raw) {
			const data = JSON.parse(raw);
			project = Object.assign(defaultProject(), data);
			project.settings = Object.assign(
				defaultProject().settings,
				data.settings || {}
			);
			project.scenes = data.scenes || [];
		}
	} catch (e) {
		setStatus("Nu am putut încărca proiectul local: " + e.message, true);
	}
	applySettings();
	renderScenes();
	// Nimic nu porneste singur la incarcarea paginii: nici cautare/
	// preselectie pe scenele vechi, nici countdown automat.
}

// ---------- durate si acoperire ----------

function estimateDuration(narration) {
	const words = String(narration || "").trim().split(/\s+/).filter(Boolean).length;
	return words ? words / 2.5 : 0;
}

function sceneNeededDuration(scene) {
	if (scene.audio && scene.audio.duration) return scene.audio.duration;
	if (scene.est_duration) return scene.est_duration;
	return estimateDuration(scene.narration);
}

function selectedDuration(scene) {
	return (scene.selected || []).reduce((sum, item) => {
		if (item.type === "photo") return sum + PHOTO_COVERAGE_SECONDS;
		return sum + (Number(item.duration) || 0);
	}, 0);
}

function fmtSeconds(value) {
	return (Math.round(value * 10) / 10).toString().replace(".", ",") + "s";
}

// ---------- randare scene ----------

function renderScenes() {
	const container = $("scenes");
	container.innerHTML = "";
	$("no-scenes").classList.toggle("hidden", project.scenes.length > 0);
	project.scenes.forEach((scene, index) => {
		container.appendChild(sceneCard(scene, index));
	});
}

function sceneCard(scene, index) {
	const card = document.createElement("article");
	card.className = "scene-card";
	card.id = "card-" + scene.id;

	const needed = sceneNeededDuration(scene);
	const covered = selectedDuration(scene);
	const isReal = !!(scene.audio && scene.audio.duration);
	const percent = needed > 0 ? Math.min(100, (covered / needed) * 100) : 0;

	const head = document.createElement("div");
	head.className = "scene-head";
	head.innerHTML =
		'<span class="title">Scena ' +
		(index + 1) +
		"</span>" +
		'<span class="coverage">Durată ' +
		(isReal ? "" : "estimată ") +
		fmtSeconds(needed) +
		" · acoperire " +
		fmtSeconds(covered) +
		" / " +
		fmtSeconds(needed) +
		'<span class="coverage-bar"><span class="coverage-fill' +
		(covered >= needed && needed > 0 ? " full" : "") +
		'" style="display:block;width:' +
		percent +
		'%"></span></span></span>';
	card.appendChild(head);

	card.appendChild(
		textField("Narațiune", scene.narration, 3, (value) => {
			scene.narration = value;
			// Editarea naratiunii invalideaza audio-ul scenei.
			scene.audio = null;
			scene.est_duration = estimateDuration(value);
			scheduleSave();
			refreshCardHead(scene, index);
		})
	);
	card.appendChild(
		textField("Descriere vizuală (engleză)", scene.visual || "", 2, (value) => {
			scene.visual = value;
			scheduleSave();
		})
	);

	// Keywords: chips editabile + adaugare manuala.
	const kwLabel = document.createElement("div");
	kwLabel.innerHTML = "<strong>Keywords</strong> <span class='muted'>(engleză)</span>";
	card.appendChild(kwLabel);
	const chips = document.createElement("div");
	chips.className = "chips";
	(scene.keywords || []).forEach((keyword, kwIndex) => {
		const chip = document.createElement("span");
		chip.className = "chip";
		chip.innerHTML =
			escapeHtml(keyword) +
			'<button type="button" title="Șterge keyword">×</button>';
		chip.querySelector("button").addEventListener("click", () => {
			scene.keywords.splice(kwIndex, 1);
			scheduleSave();
			renderScenes();
		});
		chips.appendChild(chip);
	});
	const kwInput = document.createElement("input");
	kwInput.type = "text";
	kwInput.className = "keyword-input";
	kwInput.dataset.sceneId = scene.id;
	kwInput.placeholder = "keyword nou + Enter";
	kwInput.setAttribute("enterkeyhint", "done");
	const addKeyword = () => {
		const value = kwInput.value.trim();
		if (!value) return;
		scene.keywords = scene.keywords || [];
		if (!scene.keywords.includes(value)) scene.keywords.push(value);
		scheduleSave();
		renderScenes();
		// Re-randarea recreeaza DOM-ul; readucem focusul in inputul
		// aceleiasi scene, altfel browserul sare la campul urmator.
		const fresh = document.querySelector(
			'.keyword-input[data-scene-id="' + scene.id + '"]'
		);
		if (fresh) fresh.focus();
	};
	kwInput.addEventListener("keydown", (event) => {
		if (event.key === "Enter" || event.keyCode === 13) {
			event.preventDefault();
			event.stopPropagation();
			addKeyword();
		}
	});
	const kwAddBtn = document.createElement("button");
	kwAddBtn.type = "button";
	kwAddBtn.className = "secondary small";
	kwAddBtn.textContent = "+ Adaugă";
	kwAddBtn.addEventListener("click", addKeyword);
	chips.appendChild(kwInput);
	chips.appendChild(kwAddBtn);
	card.appendChild(chips);

	// Seturi alternative de keywords (din regenerari anterioare).
	if (scene.keyword_alternatives && scene.keyword_alternatives.length) {
		const alt = document.createElement("div");
		alt.className = "alternatives";
		alt.innerHTML = "<span class='muted'>Alternative:</span> ";
		scene.keyword_alternatives.forEach((set) => {
			const btn = document.createElement("button");
			btn.type = "button";
			btn.className = "secondary small";
			btn.textContent = set.join(" · ");
			btn.addEventListener("click", () => {
				scene.keywords = set.slice();
				scheduleSave();
				renderScenes();
			});
			alt.appendChild(btn);
		});
		card.appendChild(alt);
	}

	const actions = document.createElement("div");
	actions.className = "actions";
	const regenBtn = document.createElement("button");
	regenBtn.type = "button";
	regenBtn.className = "secondary";
	regenBtn.textContent = "Regenerează keywords cu AI";
	regenBtn.addEventListener("click", () => regenerateKeywords(scene, regenBtn));
	const searchBtn = document.createElement("button");
	searchBtn.type = "button";
	searchBtn.textContent = "Caută clipuri";
	searchBtn.addEventListener("click", () => searchScene(scene, searchBtn));
	const photoBtn = document.createElement("button");
	photoBtn.type = "button";
	photoBtn.className = "secondary";
	photoBtn.textContent = "Caută fotografii";
	photoBtn.title = "Doar foto, dacă video-urile nu se potrivesc";
	photoBtn.addEventListener("click", () =>
		searchScene(scene, photoBtn, "photo")
	);
	actions.appendChild(regenBtn);
	actions.appendChild(searchBtn);
	actions.appendChild(photoBtn);
	card.appendChild(actions);

	const errors = document.createElement("div");
	errors.className = "search-errors";
	errors.id = "errors-" + scene.id;
	card.appendChild(errors);

	// Selectia curenta, ordonabila prin drag.
	const selLabel = document.createElement("div");
	selLabel.innerHTML =
		"<strong>Selecție</strong> <span class='muted'>(trage pentru reordonare)</span>";
	card.appendChild(selLabel);
	const selList = document.createElement("div");
	selList.className = "selected-list";
	(scene.selected || []).forEach((item, itemIndex) => {
		selList.appendChild(selectedItem(scene, item, itemIndex));
	});
	if (!(scene.selected || []).length) {
		selList.innerHTML = "<span class='muted'>Nimic selectat încă.</span>";
	}
	card.appendChild(selList);

	// Candidatii ultimei cautari (doar in memorie).
	const candidates = candidatesByScene[scene.id] || [];
	if (candidates.length) {
		const grid = document.createElement("div");
		grid.className = "candidates";
		candidates.forEach((candidate) => {
			grid.appendChild(candidateCard(scene, candidate));
		});
		card.appendChild(grid);
	}

	return card;
}

function refreshCardHead(scene, index) {
	// Re-randare completa ar pierde focusul din textarea; actualizam
	// doar antetul cardului.
	const card = $("card-" + scene.id);
	if (!card) return;
	const fresh = sceneCard(scene, index);
	const oldHead = card.querySelector(".scene-head");
	const newHead = fresh.querySelector(".scene-head");
	if (oldHead && newHead) oldHead.replaceWith(newHead);
}

function textField(label, value, rows, onChange) {
	const wrap = document.createElement("label");
	wrap.textContent = label;
	const textarea = document.createElement("textarea");
	textarea.rows = rows;
	textarea.value = value || "";
	textarea.addEventListener("input", () => onChange(textarea.value));
	wrap.appendChild(textarea);
	return wrap;
}

function selectedItem(scene, item, itemIndex) {
	const el = document.createElement("div");
	el.className = "selected-item";
	el.draggable = true;
	el.dataset.index = itemIndex;
	const duration =
		item.type === "photo" ? "foto" : fmtSeconds(Number(item.duration) || 0);
	el.innerHTML =
		(item.thumb ? '<img src="' + escapeHtml(item.thumb) + '" alt="" />' : "") +
		"<span>" +
		escapeHtml(item.source) +
		" · " +
		duration +
		"</span>" +
		(item.auto ? '<span class="badge">auto</span>' : "") +
		'<button type="button" title="Șterge din selecție">×</button>';
	el.querySelector("button").addEventListener("click", () => {
		scene.selected.splice(itemIndex, 1);
		scheduleSave();
		renderScenes();
		stopAutoMode();
	});
	el.addEventListener("dragstart", (event) => {
		el.classList.add("dragging");
		event.dataTransfer.setData("text/plain", String(itemIndex));
	});
	el.addEventListener("dragend", () => el.classList.remove("dragging"));
	el.addEventListener("dragover", (event) => event.preventDefault());
	el.addEventListener("drop", (event) => {
		event.preventDefault();
		const from = Number(event.dataTransfer.getData("text/plain"));
		if (Number.isNaN(from) || from === itemIndex) return;
		const moved = scene.selected.splice(from, 1)[0];
		scene.selected.splice(itemIndex, 0, moved);
		scheduleSave();
		renderScenes();
	});
	return el;
}

function candidateCard(scene, candidate) {
	const el = document.createElement("div");
	el.className = "candidate";
	const resolution =
		candidate.width && candidate.height
			? candidate.width + "×" + candidate.height
			: "";
	const duration =
		candidate.type === "photo"
			? "foto"
			: fmtSeconds(Number(candidate.duration) || 0);
	el.innerHTML =
		(candidate.thumb
			? '<img src="' + escapeHtml(candidate.thumb) + '" alt="" loading="lazy" />'
			: "") +
		'<div class="meta">' +
		'<div class="title" title="' +
		escapeHtml(candidate.title || "") +
		'">' +
		escapeHtml(candidate.title || candidate.source + " " + candidate.id) +
		"</div>" +
		"<div>" +
		escapeHtml(candidate.source) +
		" · " +
		duration +
		(resolution ? " · " + resolution : "") +
		(candidate.score != null ? " · scor " + candidate.score : "") +
		(candidate.clip_score != null
			? ' <span class="badge clip-badge">CLIP ' + candidate.clip_score + "</span>"
			: "") +
		"</div></div>";

	// Preview la click pe thumbnail.
	const img = el.querySelector("img");
	if (img && candidate.preview_url) {
		img.title = "Click pentru preview";
		img.addEventListener("click", () => {
			if (candidate.type === "video") {
				const video = document.createElement("video");
				video.src = candidate.preview_url;
				video.controls = true;
				video.autoplay = true;
				video.loop = true;
				img.replaceWith(video);
			} else {
				window.open(candidate.preview_url, "_blank");
			}
		});
	}

	const btn = document.createElement("button");
	btn.type = "button";
	btn.className = "small";
	const already = (scene.selected || []).some(
		(item) => item.source === candidate.source && String(item.id) === String(candidate.id)
	);
	btn.textContent = already ? "Selectat ✓" : "Selectează";
	btn.disabled = already;
	btn.addEventListener("click", () => {
		scene.selected = scene.selected || [];
		scene.selected.push(toSelected(candidate, false));
		scheduleSave();
		renderScenes();
		stopAutoMode();
	});
	el.appendChild(btn);
	return el;
}

function toSelected(candidate, auto) {
	return {
		source: candidate.source,
		type: candidate.type,
		id: candidate.id,
		thumb: candidate.thumb || null,
		preview_url: candidate.preview_url || null,
		download_url: candidate.download_url || null,
		duration: candidate.duration != null ? candidate.duration : null,
		width: candidate.width || null,
		height: candidate.height || null,
		title: candidate.title || null,
		auto: !!auto,
		local_path: null,
	};
}

// ---------- actiuni per scena ----------

async function regenerateKeywords(scene, button) {
	stopAutoMode();
	button.disabled = true;
	try {
		const tried = triedKeywordSets[scene.id] || [];
		const avoid = tried.concat(
			scene.keywords && scene.keywords.length ? [scene.keywords] : []
		);
		const data = await apiPost(
			"/api/scenes/keywords",
			Object.assign(
				{
					narration: scene.narration,
					visual: scene.visual || "",
					avoid: avoid,
				},
				aiSelection()
			)
		);
		const sets = data.keyword_sets || [];
		if (!sets.length) throw new Error("AI-ul nu a întors keywords.");
		triedKeywordSets[scene.id] = avoid.concat(sets);
		scene.keywords = sets[0].slice();
		scene.keyword_alternatives = sets.slice(1);
		scheduleSave();
		renderScenes();
		setStatus("Keywords regenerate pentru scena " + scene.id + ".");
	} catch (e) {
		setStatus("Regenerarea keywords a eșuat: " + e.message, true);
	} finally {
		button.disabled = false;
	}
}

async function searchScene(scene, button, typeOverride, generation) {
	if (generation == null) generation = projectGeneration;
	if (!(scene.keywords || []).length) {
		setStatus("Scena " + scene.id + " nu are keywords. Adaugă sau regenerează.", true);
		return [];
	}
	const sources = Array.from(
		document.querySelectorAll(".media-source:checked")
	).map((el) => el.value);
	if (!sources.length) {
		setStatus("Selectează cel puțin o sursă media.", true);
		return [];
	}
	const buttonLabel = button ? button.textContent : "";
	if (button) stopAutoMode();
	if (button) {
		button.disabled = true;
		button.textContent = "Caut…";
	}
	try {
		const data = await apiPost("/api/media/search", {
			keywords: scene.keywords,
			sources: sources,
			type: typeOverride || $("media-type").value,
			orientation: $("format").value,
			per_keyword: 6,
			visual: scene.visual || "",
			clip_enabled: $("clip-enabled").checked,
		});
		if (generation !== projectGeneration) return []; // proiect inlocuit intre timp
		const candidates = data.candidates || [];
		candidatesByScene[scene.id] = candidates;
		// Preselectie automata daca selectia e goala sau e tot una
		// automata anterioara (re-cautarea o actualizeaza, inclusiv
		// dupa re-ranking CLIP). Selectia manuala nu e atinsa.
		const onlyAuto =
			(scene.selected || []).length === 1 && scene.selected[0].auto;
		if (
			candidates.length &&
			(!(scene.selected || []).length || onlyAuto)
		) {
			const wantPhoto =
				typeOverride === "photo" ||
				(!typeOverride && $("media-type").value === "photo");
			const firstVideo = candidates.find((c) => c.type === "video");
			const scored = candidates.filter((c) => c.clip_score != null);
			const bestPhoto = scored
				.filter((c) => c.type === "photo")
				.sort((a, b) => b.clip_score - a.clip_score)[0];
			const bestVideo = scored
				.filter((c) => c.type === "video")
				.sort((a, b) => b.clip_score - a.clip_score)[0];
			let pick;
			if (wantPhoto || !firstVideo) {
				pick = candidates[0];
			} else if (
				bestPhoto &&
				(!bestVideo || bestPhoto.clip_score >= bestVideo.clip_score + 0.02)
			) {
				// O foto clar mai relevanta vizual decat cel mai bun
				// video castiga preselectia; fara scoruri CLIP ramane
				// regula veche (video preferat, foto e rezerva).
				pick = bestPhoto;
			} else {
				pick = firstVideo;
			}
			scene.selected = [toSelected(pick, true)];
			scheduleSave();
		}
		renderScenes();
		const errors = data.errors || {};
		const errorText = Object.keys(errors)
			.map((source) => source + ": " + errors[source])
			.join(" · ");
		const errorsEl = $("errors-" + scene.id);
		if (errorsEl && errorText) {
			errorsEl.textContent = "Surse cu probleme: " + errorText;
		}
		const clipScored = candidates.filter(
			(c) => c.clip_score != null
		).length;
		setStatus(
			"Scena " + scene.id + ": " + candidates.length + " candidați găsiți." +
				(clipScored ? " CLIP a scorat " + clipScored + "." : "")
		);
		// Selectia tocmai s-a putut completa: countdown-ul automat
		// trebuie (re)pornit, altfel pasul urmator nu mai e anuntat.
		maybeScheduleAuto();
		return candidates;
	} catch (e) {
		setStatus("Căutarea a eșuat: " + e.message, true);
		return [];
	} finally {
		if (button) {
			button.disabled = false;
			button.textContent = buttonLabel;
		}
	}
}

// Cauta automat toate scenele fara selectie si preselecteaza primul
// candidat in fiecare. Trei scene in paralel; ritmul per provider e
// tinut in backend (throttle + cooldown la 429), deci paralelismul nu
// mai loveste cota API.
async function searchAllScenes(generation) {
	if (generation == null) generation = projectGeneration;
	cancelAuto();
	const pending = (project.scenes || []).filter(
		(scene) => !(scene.selected || []).length && (scene.keywords || []).length
	);
	if (!pending.length) return;
	let done = 0;
	let next = 0;
	async function worker() {
		while (next < pending.length) {
			if (generation !== projectGeneration) return;
			const scene = pending[next];
			next += 1;
			await searchScene(scene, null, null, generation);
			done += 1;
			setStatus(
				"Caut clipuri și preselectez: " + done + "/" + pending.length + " scene…"
			);
		}
	}
	await Promise.all([worker(), worker(), worker()]);
	if (generation !== projectGeneration) return;
	setStatus("Clipuri preselectate pentru " + pending.length + " scene. Corectează unde e cazul.");
}

// ---------- script si scene ----------

async function generateScript(button) {
	const subject = $("subject").value.trim();
	if (!subject) {
		setStatus("Completează subiectul întâi.", true);
		return;
	}
	stopAutoMode();
	projectGeneration += 1;
	const generation = projectGeneration;
	button.disabled = true;
	try {
		const data = await apiPost(
			"/api/script/generate",
			Object.assign(
				{
					subject: subject,
					target_seconds: Number($("target-seconds").value) || 60,
				},
				aiSelection()
			)
		);
		if (generation !== projectGeneration) return; // actiune mai noua intre timp
		$("script").value = data.script || "";
		scheduleSave();
		setStatus("Script generat. Îl poți edita înainte de împărțirea în scene.");
	} catch (e) {
		if (generation === projectGeneration) {
			setStatus("Generarea scriptului a eșuat: " + e.message, true);
		}
	} finally {
		button.disabled = false;
	}
}

async function splitScenes(button) {
	const script = $("script").value.trim();
	if (!script) {
		setStatus("Scriptul e gol.", true);
		return;
	}
	stopAutoMode();
	projectGeneration += 1;
	const generation = projectGeneration;
	button.disabled = true;
	try {
		const data = await apiPost(
			"/api/scenes/split",
			Object.assign(
				{
					script: script,
					target_scene_seconds:
						Number($("target-scene-seconds").value) || 7,
				},
				aiSelection()
			)
		);
		if (generation !== projectGeneration) return; // actiune mai noua intre timp
		project.output_path = null;
		project.audio_path = null;
		project.scenes = (data.scenes || []).map((scene, i) => ({
			id: scene.id || "s" + (i + 1),
			narration: scene.narration || "",
			visual: scene.visual || "",
			keywords: scene.keywords || [],
			keyword_alternatives: scene.keyword_alternatives || [],
			est_duration:
				scene.est_duration || estimateDuration(scene.narration),
			audio: null,
			selected: [],
		}));
		candidatesByScene = {};
		triedKeywordSets = {};
		$("split-source").textContent =
			data.source === "fallback"
				? "(împărțire automată, fără AI)"
				: "(împărțire cu AI)";
		scheduleSave();
		renderScenes();
		setStatus(project.scenes.length + " scene create. Caut clipuri…");
		await searchAllScenes(generation);
		if (generation === projectGeneration) maybeScheduleAuto();
	} catch (e) {
		if (generation === projectGeneration) {
			setStatus("Împărțirea în scene a eșuat: " + e.message, true);
		}
	} finally {
		button.disabled = false;
	}
}

// ---------- progres, voce, randare ----------

function startPolling() {
	stopPolling();
	lastProgressMessage = null;
	pollTimer = setInterval(async () => {
		try {
			const response = await fetch("/check_messages");
			const data = await response.json();
			if (typeof data === "string" && data && data !== lastProgressMessage) {
				lastProgressMessage = data;
				const box = $("progress");
				box.textContent += data + "\n";
				box.scrollTop = box.scrollHeight;
			}
		} catch (e) {
			/* polling-ul nu trebuie sa omoare pagina */
		}
	}, 1000);
}

function stopPolling() {
	if (pollTimer) clearInterval(pollTimer);
	pollTimer = null;
}

async function generateVoiceover(button) {
	if (!project.scenes.length) {
		setStatus("Nu există scene. Împarte scriptul în scene întâi.", true);
		return false;
	}
	cancelAuto();
	if ($("use-music").checked && !$("bg-song").value) {
		await pickRandomSong();
	}
	if (!(await saveProject())) return false;
	button.disabled = true;
	$("progress").textContent = "";
	startPolling();
	try {
		const data = await apiPost("/api/project/voiceover", {
			voice: currentVoice(),
			ttsengine: $("tts-engine").value,
			pause_seconds: pauseSeconds(),
			use_music: $("use-music").checked,
			bgSong: $("bg-song").value || null,
		});
		if (data.project) {
			project = Object.assign(defaultProject(), data.project);
			project.settings = Object.assign(
				defaultProject().settings,
				data.project.settings || {}
			);
			applySettings();
			renderScenes();
		}
		project.output_path = null;
		saveLocalProject();
		updateVoicePreview(true);
		setStatus("Voce generată. O poți asculta mai jos, înainte de video.");
		maybeScheduleAuto();
		return true;
	} catch (e) {
		setStatus("Generarea vocii a eșuat: " + e.message, true);
		return false;
	} finally {
		stopPolling();
		button.disabled = false;
	}
}

function updateVoicePreview(forceReload) {
	const hasAudio = !!(project.audio_path || project.scenes.some((sc) => sc.audio));
	$("voice-preview").classList.toggle("hidden", !hasAudio);
	if (hasAudio && (forceReload || !$("voice-player").src)) {
		$("voice-player").src = "ttsoutput.mp3?cb=" + Date.now();
	}
}

async function renderVideo(button) {
	if (!project.scenes.length) {
		setStatus("Nu există scene de randat.", true);
		return false;
	}
	cancelAuto();
	if (!(await saveProject())) return false;
	button.disabled = true;
	$("progress").textContent = "";
	$("output-link").classList.add("hidden");
	document
		.querySelectorAll(".scene-card.problem")
		.forEach((el) => el.classList.remove("problem"));
	startPolling();
	try {
		const data = await apiPost("/api/project/render", {
			format: $("format").value,
			subtitles_position: $("subtitles-position").value,
			use_music: $("use-music").checked,
			bgSong: $("bg-song").value || null,
		});
		const link = $("output-link");
		link.href = data.output_url || "output.mp4";
		link.classList.remove("hidden");
		setStatus("Video generat.");
		return true;
	} catch (e) {
		setStatus("Randarea a eșuat: " + e.message, true);
		const problemScenes = (e.data && e.data.scenes) || [];
		problemScenes.forEach((sceneId) => {
			const card = $("card-" + sceneId);
			if (card) card.classList.add("problem");
		});
		if (problemScenes.length) {
			const first = $("card-" + problemScenes[0]);
			if (first) first.scrollIntoView({ behavior: "smooth" });
		}
	} finally {
		stopPolling();
		button.disabled = false;
	}
}

// ---------- muzica de fundal ----------
// Modelul vechi (genre/mood/artist/title/instrument), dar asezat
// compact: un <details> in panoul "Voce si video", filtre pe un rand,
// rezultate intr-o lista derulabila, click = selecteaza + descarca.

let songFiltersLoaded = false;
let lastSongResults = [];

function setSongLabel(label) {
	const el = $("song-label");
	el.dataset.label = label || "";
	el.textContent = label || "niciuna selectată";
}

async function loadSongFilters() {
	if (songFiltersLoaded) return;
	songFiltersLoaded = true;
	const fill = async (path, selectId) => {
		try {
			const values = await (await fetch(path)).json();
			const select = $(selectId);
			(values || [])
				.filter(Boolean)
				.sort((a, b) => String(a).localeCompare(String(b)))
				.forEach((value) => {
					const option = document.createElement("option");
					option.value = value;
					option.textContent = value;
					select.appendChild(option);
				});
		} catch (e) {
			/* filtrele raman goale; cautarea fara filtru merge oricum */
		}
	};
	await Promise.all([
		fill("/songs/genres", "song-genre"),
		fill("/songs/moods", "song-mood"),
		fill("/songs/instruments", "song-instrument"),
	]);
}

function songFilterParams() {
	const params = new URLSearchParams();
	const fields = [
		["genre", "song-genre"],
		["mood", "song-mood"],
		["instrument", "song-instrument"],
		["artist", "song-artist"],
		["title", "song-title"],
	];
	for (const [name, id] of fields) {
		const value = $(id).value.trim();
		if (value) params.set(name, value);
	}
	return params;
}

async function fetchFilteredSongs() {
	const params = songFilterParams();
	const url = "/songs" + (params.toString() ? "?" + params.toString() : "");
	const data = await (await fetch(url)).json();
	return Object.values(data || {});
}

async function searchSongs(button) {
	button.disabled = true;
	try {
		lastSongResults = await fetchFilteredSongs();
		renderSongResults();
	} catch (e) {
		setStatus("Căutarea melodiilor a eșuat: " + e.message, true);
	} finally {
		button.disabled = false;
	}
}

function renderSongResults() {
	const box = $("song-results");
	box.innerHTML = "";
	$("song-count").textContent = lastSongResults.length
		? lastSongResults.length + " melodii" +
			(lastSongResults.length > 50 ? " (primele 50 afișate)" : "")
		: "Nicio melodie pentru filtrul ăsta.";
	lastSongResults.slice(0, 50).forEach((song) => {
		const row = document.createElement("button");
		row.type = "button";
		row.className = "song-row";
		row.textContent =
			song.title + " — " + song.artist +
			" · " + (song.genre || "") +
			(song.mood ? " · " + song.mood : "");
		row.addEventListener("click", () => selectSong(song, row));
		box.appendChild(row);
	});
}

async function selectSong(song, row) {
	const label = song.title + " — " + song.artist;
	setStatus("Descarc melodia: " + label + "…");
	try {
		const id = extractGoogleDriveId(song.url);
		const data = await downloadSongById(id);
		if (data.downloaded !== "true") {
			throw new Error("descărcarea a eșuat");
		}
		$("bg-song").value = data.filename;
		setSongLabel(label);
		$("use-music").checked = true;
		showSongPlayer($("song-player"), data.filename, false);
		document
			.querySelectorAll(".song-row.selected")
			.forEach((el) => el.classList.remove("selected"));
		if (row) row.classList.add("selected");
		scheduleSave();
		setStatus("Melodie selectată: " + label + ".");
		return true;
	} catch (e) {
		setStatus("Melodia nu a putut fi descărcată: " + e.message, true);
		return false;
	}
}

async function pickRandomSong() {
	try {
		const songs = await fetchFilteredSongs();
		if (!songs.length) {
			setStatus("Nicio melodie pentru filtrul ales.", true);
			return false;
		}
		const song = songs[Math.floor(Math.random() * songs.length)];
		return await selectSong(song, null);
	} catch (e) {
		setStatus("Melodia aleatorie a eșuat: " + e.message, true);
		return false;
	}
}

// ---------- mod automat ----------
// Daca modul automat e pornit si utilizatorul nu intervine timp de
// N secunde, pasul urmator (voce, apoi video) porneste singur.
// Orice interactiune reseteaza numaratoarea; erorile opresc modul.

let autoTimer = null;
let autoRemaining = 0;
let autoStep = null; // "voice" | "render"

function autoDelaySeconds() {
	return Number($("auto-delay").value) || 15;
}

function nextAutoStep() {
	if (!project.scenes.length) return null;
	if (project.scenes.some((scene) => !(scene.selected || []).length)) return null;
	if (project.scenes.some((scene) => !scene.audio)) return "voice";
	if (!project.output_path) return "render";
	return null;
}

function maybeScheduleAuto() {
	cancelAuto();
	if (!$("auto-mode").checked) return;
	autoStep = nextAutoStep();
	if (!autoStep) return;
	autoRemaining = autoDelaySeconds();
	updateAutoCountdown();
	autoTimer = setInterval(autoTick, 1000);
}

function updateAutoCountdown() {
	$("auto-countdown").textContent = autoStep
		? "Automat: " +
			(autoStep === "voice" ? "generez vocea" : "generez video") +
			" în " + autoRemaining + "s (intervino ca să amâni)"
		: "";
}

function autoTick() {
	autoRemaining -= 1;
	if (autoRemaining > 0) {
		updateAutoCountdown();
		return;
	}
	const step = autoStep;
	cancelAuto();
	// Starea s-a putut schimba intre timp (ex. naratiune editata):
	// nu rula pasul vechi, reprogrameaza dupa starea curenta.
	if (nextAutoStep() !== step) {
		maybeScheduleAuto();
		return;
	}
	if (step === "voice") generateVoiceover($("generate-voiceover"));
	else if (step === "render") renderVideo($("render"));
}

function cancelAuto() {
	if (autoTimer) clearInterval(autoTimer);
	autoTimer = null;
	autoStep = null;
	const el = $("auto-countdown");
	if (el) el.textContent = "";
}

function stopAutoMode() {
	// O actiune explicita a utilizatorului (generare, impartire,
	// cautare manuala, selectie manuala, editare) opreste modul
	// automat de tot, nu doar restarteaza countdown-ul: altfel pasul
	// automat pornea pe proiectul vechi in timp ce utilizatorul
	// lucra deja la alt subiect. Se reporneste doar manual, din bifa.
	cancelAuto();
	const box = $("auto-mode");
	if (box && box.checked) {
		box.checked = false;
		scheduleSave();
	}
}

function noteUserActivity(event) {
	if (!autoTimer) return;
	// Comutarea modului automat insusi nu conteaza ca interventie.
	if (event.target && (event.target.id === "auto-mode" || event.target.id === "auto-delay")) return;
	// Editarea de text e interventie: opreste modul automat.
	if (
		event.type === "input" &&
		event.target &&
		(event.target.tagName === "TEXTAREA" ||
			(event.target.tagName === "INPUT" && event.target.type === "text"))
	) {
		stopAutoMode();
		return;
	}
	autoRemaining = autoDelaySeconds();
	updateAutoCountdown();
}

// ---------- initializare ----------

function bindGlobalControls() {
	[
		"subject",
		"script",
		"target-seconds",
		"target-scene-seconds",
		"format",
		"subtitles-position",
		"use-music",
		"voice-microsoft",
		"voice-tiktok",
		"voice-gemini",
		"g4f-model",
	].forEach((id) => {
		$(id).addEventListener("input", scheduleSave);
		$(id).addEventListener("change", scheduleSave);
	});
	$("ai-model").addEventListener("change", () => {
		updateAiModelVisibility();
		scheduleSave();
	});
	$("tts-engine").addEventListener("change", () => {
		updateEngineVisibility();
		scheduleSave();
	});
	$("use-music").addEventListener("change", () => {
		if ($("use-music").checked && !$("bg-song").value) pickRandomSong();
	});
	$("music-box").addEventListener("toggle", () => {
		if ($("music-box").open) loadSongFilters();
	});
	$("search-songs").addEventListener("click", (event) =>
		searchSongs(event.currentTarget)
	);
	$("random-song").addEventListener("click", pickRandomSong);
	["song-artist", "song-title"].forEach((id) => {
		$(id).addEventListener("keydown", (event) => {
			if (event.key === "Enter") searchSongs($("search-songs"));
		});
	});
	$("clip-enabled").addEventListener("change", scheduleSave);
	$("auto-mode").addEventListener("change", () => {
		scheduleSave();
		if ($("auto-mode").checked) maybeScheduleAuto();
		else cancelAuto();
	});
	$("auto-delay").addEventListener("change", () => {
		scheduleSave();
		if ($("auto-mode").checked) maybeScheduleAuto();
	});
	["pointerdown", "keydown", "input"].forEach((type) =>
		document.addEventListener(type, noteUserActivity, true)
	);
	$("voice-sample").addEventListener("click", (event) =>
		playVoiceSample(event.currentTarget)
	);
	$("generate-script").addEventListener("click", (event) =>
		generateScript(event.currentTarget)
	);
	$("split-scenes").addEventListener("click", (event) =>
		splitScenes(event.currentTarget)
	);
	$("generate-voiceover").addEventListener("click", (event) =>
		generateVoiceover(event.currentTarget)
	);
	$("render").addEventListener("click", (event) =>
		renderVideo(event.currentTarget)
	);
}

async function loadClipStatus() {
	try {
		const response = await fetch("/api/clip/status");
		const data = await response.json();
		$("clip-status").textContent = data.available
			? "(activ, " + data.threads + " thread-uri)"
			: data.installed
				? "(dezactivat din .env: CLIP_ENABLED)"
				: "(neinstalat: python scripts/setup_clip.py)";
		$("clip-enabled").disabled = !data.available;
	} catch (e) {
		$("clip-status").textContent = "";
	}
}

document.addEventListener("DOMContentLoaded", () => {
	bindGlobalControls();
	loadProject();
	loadClipStatus();
});
