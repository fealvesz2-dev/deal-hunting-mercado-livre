async () => {
  const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

  const normalizeText = (value) => {
    if (!value) return null;
    const cleaned = value
      .replace(/\u00a0/g, " ")
      .replace(/[\r\n]+/g, " ")
      .replace(/\s+/g, " ")
      .trim();
    return cleaned.length > 0 ? cleaned : null;
  };

  // Scroll progressivo para garantir carregamento de elementos lazy
  const step = 800;
  let currentY = 0;
  while (currentY < document.body.scrollHeight) {
    window.scrollTo(0, currentY);
    await sleep(150);
    currentY += step;
  }
  window.scrollTo(0, document.body.scrollHeight);
  await sleep(250);
  window.scrollTo(0, 0);

  const extractMoney = (el) => {
    if (!el) return null;
    const fractionEl = el.querySelector(".andes-money-amount__fraction");
    const centsEl = el.querySelector(".andes-money-amount__cents");
    if (fractionEl) {
      const fraction = normalizeText(fractionEl.textContent) || "";
      const cents = centsEl ? normalizeText(centsEl.textContent) : null;
      if (fraction) {
        return cents ? `R$ ${fraction},${cents}` : `R$ ${fraction}`;
      }
    }
    return normalizeText(el.textContent);
  };

  const extractInstallments = (el) => {
    if (!el) return null;
    const clone = el.cloneNode(true);
    const amounts = clone.querySelectorAll(".andes-money-amount");
    for (const amountEl of amounts) {
      const money = extractMoney(amountEl);
      if (money) {
        amountEl.textContent = ` ${money} `;
      }
    }
    return normalizeText(clone.textContent);
  };

  const urlObj = new URL(location.href);
  const pageFromQuery = Number.parseInt(urlObj.searchParams.get("page") || "", 10);
  const currentPageText = normalizeText(
    document.querySelector(".andes-pagination__button--current")?.textContent
  );
  const pageFromDom = currentPageText ? Number.parseInt(currentPageText, 10) : NaN;
  const pagina = Number.isFinite(pageFromQuery)
    ? pageFromQuery
    : Number.isFinite(pageFromDom)
      ? pageFromDom
      : 1;

  const now = new Date();
  const pad = (n) => String(n).padStart(2, "0");
  const extractedAt = `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(
    now.getDate()
  )}T${pad(now.getHours())}:${pad(now.getMinutes())}:${pad(now.getSeconds())}`;

  const cardNodes = Array.from(document.querySelectorAll(".poly-card"));
  const cards = cardNodes.map((card, idx) => {
    const titleEl = card.querySelector(".poly-component__title");
    const anchorEl =
      titleEl?.closest("a[href]") ||
      card.querySelector("a.poly-component__title[href]") ||
      card.querySelector("a[href]");

    const currentPriceEl = card.querySelector(
      ".poly-price__current .andes-money-amount"
    );
    const prevPriceEl = card.querySelector(".andes-money-amount--previous");

    return {
      posicao: idx + 1,
      produto: normalizeText(titleEl?.textContent),
      href: anchorEl?.getAttribute("href") || null,
      vendedor: normalizeText(
        card.querySelector(".poly-component__seller")?.textContent
      ),
      selo_oferta: normalizeText(
        card.querySelector(".poly-component__poly-label")?.textContent
      ),
      valor_de: extractMoney(prevPriceEl),
      valor_para: extractMoney(currentPriceEl),
      desconto_raw: normalizeText(
        card.querySelector(".poly-price__discount-polylabel")?.textContent
      ),
      condicao_preco_raw: normalizeText(
        card.querySelector(".poly-price__unit-description")?.textContent
      ),
      parcelamento_raw: extractInstallments(
        card.querySelector(".poly-price__installments")
      ),
      cupom_raw: normalizeText(
        card.querySelector(".poly-component__coupons")?.textContent
      ),
      frete_raw: normalizeText(
        card.querySelector(".poly-component__shipping-v2")?.textContent
      ),
      review_raw: normalizeText(
        card.querySelector(".poly-component__review-compacted")?.textContent
      ),
      patrocinado: Boolean(
        card.querySelector(".poly-component__ads-promotions")
      ),
    };
  });

  const nextUrl =
    document
      .querySelector(".andes-pagination__button--next a[href]")
      ?.getAttribute("href") || null;

  const paginationRoot = document.querySelector(".andes-pagination");
  const pageCountText = normalizeText(
    document.querySelector(".andes-pagination__page-count")?.textContent
  );
  let pageCountFromLabel = null;
  if (pageCountText) {
    const matches = pageCountText.match(/(\d+)/g);
    if (matches && matches.length > 0) {
      const parsedLabel = Number.parseInt(matches[matches.length - 1], 10);
      if (Number.isFinite(parsedLabel) && parsedLabel >= 1) {
        pageCountFromLabel = parsedLabel;
      }
    }
  }

  let maxVisiblePage = null;
  const paginationButtons = Array.from(
    document.querySelectorAll(".andes-pagination__button")
  );
  for (const btn of paginationButtons) {
    if (
      btn.classList.contains("andes-pagination__button--back") ||
      btn.classList.contains("andes-pagination__button--next")
    ) {
      continue;
    }
    const btnLink = btn.querySelector("a[href]");
    const rawHref = btnLink?.getAttribute("href");
    if (rawHref) {
      try {
        const parsedUrl = new URL(rawHref, location.origin);
        const pageParam = Number.parseInt(
          parsedUrl.searchParams.get("page") || "",
          10
        );
        if (Number.isFinite(pageParam) && pageParam >= 1) {
          maxVisiblePage =
            maxVisiblePage === null
              ? pageParam
              : Math.max(maxVisiblePage, pageParam);
        }
      } catch {
        // Ignora href malformado e tenta texto do botao
      }
    }
    const btnText = normalizeText(btn.textContent);
    if (btnText && /^\d+$/.test(btnText)) {
      const parsedBtn = Number.parseInt(btnText, 10);
      if (Number.isFinite(parsedBtn) && parsedBtn >= 1) {
        maxVisiblePage =
          maxVisiblePage === null
            ? parsedBtn
            : Math.max(maxVisiblePage, parsedBtn);
      }
    }
  }

  let totalPagesDetected = null;
  let paginationSource = "unknown";
  if (pageCountFromLabel !== null && maxVisiblePage !== null) {
    if (pageCountFromLabel >= maxVisiblePage) {
      totalPagesDetected = pageCountFromLabel;
      paginationSource = "page_count_label";
    } else {
      totalPagesDetected = maxVisiblePage;
      paginationSource = "pagination_buttons";
    }
  } else if (pageCountFromLabel !== null) {
    totalPagesDetected = pageCountFromLabel;
    paginationSource = "page_count_label";
  } else if (maxVisiblePage !== null) {
    totalPagesDetected = maxVisiblePage;
    paginationSource = "pagination_buttons";
  } else if (!paginationRoot && !nextUrl && cards.length > 0) {
    totalPagesDetected = 1;
    paginationSource = "single_page";
  }

  const firstParent = cardNodes[0]?.parentElement || null;
  const gridItemsCount = firstParent ? firstParent.children.length : 0;
  const sponsoredCards = cards.filter((c) => c.patrocinado).length;
  const organicCards = cards.length - sponsoredCards;

  const navMenu = document.querySelector("#nav-header-menu");
  const hasUserMenu = Boolean(
    document.querySelector(
      '[data-js="user-menu"], .nav-header-user, #nav-header-user-switch, .nav-header-user-myml'
    )
  );
  const hasLoginLink = Boolean(
    navMenu?.querySelector('a[href*="registration"], a[href*="login"]')
  );
  const authenticated = hasUserMenu || !hasLoginLink;

  return {
    meta: {
      url: location.href,
      title: document.title,
      pagina,
      extracted_at: extractedAt,
      authenticated,
      grid_items_count: gridItemsCount,
      total_cards: cards.length,
      organic_cards: organicCards,
      sponsored_cards: sponsoredCards,
      next_url: nextUrl,
      total_pages_detected: totalPagesDetected,
      pagination_source: paginationSource,
    },
    cards,
  };
}
