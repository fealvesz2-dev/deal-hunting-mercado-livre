async () => {
  const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

  const normalizeText = (value) => {
    if (!value) return null;
    const cleaned = String(value)
      .replace(/\u00a0/g, " ")
      .replace(/[\r\n]+/g, " ")
      .replace(/\s+/g, " ")
      .trim();
    return cleaned.length > 0 ? cleaned : null;
  };

  // Aguarda hidratacao dos elementos principais da pagina do produto (PDP)
  for (let attempt = 0; attempt < 25; attempt += 1) {
    const hasTitle = Boolean(document.querySelector(".ui-pdp-title"));
    const hasPrice = Boolean(document.querySelector(".ui-pdp-price"));
    const hasStatusMsg = Boolean(
      document.querySelector(
        ".ui-pdp-message, #ui-pdp-main-container .andes-message"
      )
    );
    if ((hasTitle && hasPrice) || hasStatusMsg) {
      break;
    }
    await sleep(150);
  }

  // Scroll curto para hidratar cupom, frete e dados do vendedor na dobra principal
  window.scrollTo(0, 650);
  await sleep(200);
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

  const formatNodeWithMoney = (el) => {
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

  const isExcludedContainer = (el) =>
    Boolean(
      el.closest(
        ".poly-card, .ui-recommendations-carousel, .ui-pdp-other-sellers-item, [id^='other-sellers']"
      )
    );

  const extractPriceOffer = (priceEl) => {
    if (!priceEl || isExcludedContainer(priceEl)) return null;

    const fullText = normalizeText(priceEl.textContent) || "";
    if (/plano sempre novo/i.test(fullText)) {
      return null;
    }

    const secondLineEl = priceEl.querySelector(".ui-pdp-price__second-line");
    const secondLineFormatted = formatNodeWithMoney(secondLineEl) || "";
    if (/^\d+\s*x\b/i.test(secondLineFormatted)) {
      return null;
    }

    const prevAmountEl = priceEl.querySelector(
      ".ui-pdp-price__original-value, .andes-money-amount--previous"
    );
    const currentAmountEl = secondLineEl
      ? secondLineEl.querySelector(
          ".andes-money-amount:not(.andes-money-amount--previous)"
        )
      : priceEl.querySelector(
          ".andes-money-amount:not(.andes-money-amount--previous)"
        );

    const valorPara = extractMoney(currentAmountEl);
    if (!valorPara) return null;

    const valorDe = extractMoney(prevAmountEl);

    let descontoRaw = normalizeText(
      priceEl.querySelector(
        ".andes-money-amount__discount, .ui-pdp-price__second-line__label"
      )?.textContent
    );
    if (!descontoRaw || !/\d+\s*%/i.test(descontoRaw)) {
      const discMatch = (secondLineFormatted || fullText).match(
        /(\d+\s*%\s*OFF)/i
      );
      descontoRaw = discMatch ? normalizeText(discMatch[1]) : null;
    }

    let condicaoPrecoRaw = normalizeText(
      priceEl.querySelector(".ui-pdp-price-breakdown__trigger-label")
        ?.textContent
    );
    if (!condicaoPrecoRaw && /\bno\s+pix\b/i.test(fullText)) {
      const subFormatted =
        formatNodeWithMoney(priceEl.querySelector(".ui-pdp-price__subtitles")) ||
        "";
      const textWithoutSub = subFormatted
        ? fullText.replace(subFormatted, " ")
        : fullText;
      if (/\bno\s+pix\b/i.test(textWithoutSub)) {
        condicaoPrecoRaw = "no Pix";
      }
    }

    const subtitleEl =
      priceEl.querySelector("#pricing_price_subtitle") ||
      priceEl.querySelector(".ui-pdp-price__subtitles");
    let parcelamentoRaw = formatNodeWithMoney(subtitleEl);
    if (parcelamentoRaw) {
      parcelamentoRaw = normalizeText(
        parcelamentoRaw.replace(/Vendido por\b.*$/i, "")
      );
      if (parcelamentoRaw && !/\d+\s*x\b/i.test(parcelamentoRaw)) {
        parcelamentoRaw = null;
      }
    }

    const inMainPriceRow = Boolean(priceEl.closest("#price"));
    return {
      source: inMainPriceRow ? "main_price" : "buybox_offer",
      valor_de: valorDe,
      valor_para: valorPara,
      desconto_raw: descontoRaw,
      condicao_preco_raw: condicaoPrecoRaw,
      parcelamento_raw: parcelamentoRaw,
    };
  };

  const priceNodes = Array.from(document.querySelectorAll(".ui-pdp-price"));
  const buyboxOffers = [];
  for (const node of priceNodes) {
    const parsed = extractPriceOffer(node);
    if (parsed) {
      buyboxOffers.push(parsed);
    }
  }

  const primaryOffer =
    buyboxOffers.find((o) => o.source === "main_price") ||
    buyboxOffers[0] ||
    null;

  const produto = normalizeText(
    document.querySelector(".ui-pdp-title")?.textContent
  );
  const subtitleRaw = normalizeText(
    document.querySelector(".ui-pdp-subtitle")?.textContent
  );
  const avaliacaoRaw = normalizeText(
    document.querySelector(
      ".ui-pdp-header .ui-pdp-review__rating, .ui-pdp-review__rating"
    )?.textContent
  );

  const pillSelectors = [
    ".ui-pdp-promotions-pill-label__trigger",
    ".ui-pdp-header .ui-pdp-promotions-pill-label",
  ];
  const headerPills = [];
  for (const sel of pillSelectors) {
    for (const el of document.querySelectorAll(sel)) {
      if (isExcludedContainer(el)) continue;
      const txt = normalizeText(el.textContent);
      if (
        txt &&
        txt.length <= 60 &&
        !/meli d[oó]lar|cart[aã]o|full/i.test(txt) &&
        !headerPills.includes(txt)
      ) {
        headerPills.push(txt);
      }
    }
  }

  let vendedorRaw = null;
  const sellerSelectors = [
    ".ui-pdp-seller-summary__brand-title",
    "#seller",
    ".ui-seller-data-header__title",
  ];
  for (const sel of sellerSelectors) {
    const candidates = Array.from(document.querySelectorAll(sel)).filter(
      (el) => !isExcludedContainer(el)
    );
    if (candidates.length > 0) {
      const txt = normalizeText(candidates[0].textContent);
      if (txt) {
        vendedorRaw = txt;
        break;
      }
    }
  }

  let cupomRaw = null;
  const couponSelectors = [
    ".ui-vpp-coupons-awareness__checkbox-label",
    ".ui-vpp-coupons__pills-container",
    "[data-testid*='coupon']",
  ];
  for (const sel of couponSelectors) {
    const el = document.querySelector(sel);
    if (el && !isExcludedContainer(el)) {
      const txt = normalizeText(el.textContent);
      if (txt && /off|cupom|desconto/i.test(txt)) {
        cupomRaw = txt;
        break;
      }
    }
  }

  let freteRaw = null;
  const buyboxEl = document.querySelector(
    "#buybox-form, #shipping_summary, .ui-pdp-buybox"
  );
  if (buyboxEl) {
    const buyboxText = normalizeText(buyboxEl.textContent) || "";
    const shipMatch = buyboxText.match(
      /(Chegar[aá]\s+gr[aá]tis[^.!?\n]{0,35}|Frete\s+gr[aá]tis[^.!?\n]{0,25}|Chegar[aá]\s+(?:amanh[aã]|hoje|entre|na|no)[^.!?\n]{0,35})/i
    );
    if (shipMatch) {
      freteRaw = normalizeText(shipMatch[1]);
    }
  }

  const statusMessages = Array.from(
    document.querySelectorAll(
      ".ui-pdp-message, #ui-pdp-main-container .andes-message"
    )
  )
    .filter((el) => !isExcludedContainer(el))
    .map((el) => normalizeText(el.textContent))
    .filter(Boolean);

  const pausedBanner = statusMessages.some((msg) =>
    /an[uú]ncio\s+(pausado|finalizado)|indispon[ií]vel|esta\s+p[aá]gina\s+n[aã]o\s+existe|sem\s+estoque/i.test(
      msg
    )
  );
  const unavailable = Boolean(!produto || !primaryOffer || pausedBanner);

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

  const now = new Date();
  const pad = (n) => String(n).padStart(2, "0");
  const extractedAt = `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(
    now.getDate()
  )}T${pad(now.getHours())}:${pad(now.getMinutes())}:${pad(now.getSeconds())}`;

  return {
    meta: {
      url: location.href,
      title: document.title,
      extracted_at: extractedAt,
      authenticated,
      unavailable,
      status_messages: statusMessages,
    },
    pdp: {
      produto,
      subtitle_raw: subtitleRaw,
      avaliacao_raw: avaliacaoRaw,
      header_pills: headerPills,
      vendedor_raw: vendedorRaw,
      cupom_raw: cupomRaw,
      frete_raw: freteRaw,
      primary_offer: primaryOffer,
      buybox_offers: buyboxOffers,
    },
  };
}
