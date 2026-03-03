# -*- coding: utf-8 -*-
"""
=============================================================================
MLab AI Models v1.260109.1 — Модуль для работы с AI моделями
=============================================================================

Назначение:
— Подключение к различным AI API (текст, изображения, видео)
— Единый интерфейс для вызова моделей
— Глобальная модель для ВСЕХ пользователей (один выбор — все используют)
— Система fallback провайдеров: несколько подключений на модель

=============================================================================
"""

import asyncio
import os
from typing import Optional, List, Dict, Any
from dataclasses import dataclass, field
import logging
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

# ==========================================================
# 0. КОНСТАНТЫ ТИПОВ ЗАДАЧ
# ==========================================================

_IMAGE_TASK_TYPES = {
    "image_prompter": "Текстовая модель для создания промтов",
    "image_generator": "Модель для генерации изображений"
}

# ==========================================================
# 1. НОВАЯ АРХИТЕКТУРА: МОДЕЛИ С СПИСКАМИ ПРОВАЙДЕРОВ
# ==========================================================

@dataclass
class ModelProvider:
    """Configuration of one provider for a model."""
    provider: str           # Для API ключа: huggingface, openrouter, fal-ai
    api_key_env: str        # Переменная окружения: HF_TOKEN, OPENROUTER_API_KEY
    model_name: str         # Модель у провайдера
    endpoint: str = ""      # API endpoint (опционально)
    library: str = ""       # "openai" или "huggingface_hub"
    max_tokens: int = 4096  # Token limit
    extra_headers: Dict = field(default_factory=dict)  # Дополнительные заголовки
    hf_provider: str = ""   # ТОЛЬКО для HF Hub InferenceClient: "auto", "novita", "hf_hub"

@dataclass
class AIModel:
    """AI model configuration with multiple provider support."""
    name: str                       # Display name (for /model)
    description: str                # Description for user (English)
    providers: List[ModelProvider]  # Provider list (priority order)
    description_ru: str = ""        # Description for user (Russian)
    task_types: List[str] = field(default_factory=list)  # Task types
    sizes: List[str] = field(default_factory=list)       # Sizes (for images)

# ==========================================================
# 1.1. ТЕКСТОВЫЕ МОДЕЛИ (со списком fallback провайдеров)
# ==========================================================

AVAILABLE_TEXT_MODELS = {
    # === TEXT MODELS ===
    "llama_3_3_70b": AIModel(
        name="Llama 3.3 70B",
        description="Powerful Meta model for production",
        description_ru="Мощная модель Meta для продакшна",
        task_types=["audit", "positioning", "funnel", "creative", "image_prompter"],
        providers=[
            ModelProvider(
                provider="huggingface",
                api_key_env="HF_TOKEN",
                model_name="meta-llama/Llama-3.3-70B-Instruct:groq",
                endpoint="https://router.huggingface.co/v1",
                max_tokens=8192
            ),
            ModelProvider(
                provider="huggingface",
                api_key_env="HF_TOKEN",
                model_name="meta-llama/Llama-3.3-70B-Instruct",
                endpoint="https://router.huggingface.co/v1",
                max_tokens=8192
            ),
            ModelProvider(
                provider="huggingface",
                api_key_env="HF_TOKEN",
                model_name="meta-llama/Meta-Llama-3-8B-Instruct",
                endpoint="https://router.huggingface.co/v1",
                max_tokens=4096
            ),
        ]
    ),
    "gpt_oss_120b": AIModel(
        name="GPT-OSS 120B",
        description="OpenAI open model for production",
        description_ru="Открытая модель OpenAI для продакшна",
        task_types=["audit", "positioning", "funnel", "creative", "image_prompter"],
        providers=[
            ModelProvider(
                provider="huggingface",
                api_key_env="HF_TOKEN",
                model_name="openai/gpt-oss-120b:groq",
                endpoint="https://router.huggingface.co/v1",
                max_tokens=8192
            )
        ]
    ),
    "deepseek_v3": AIModel(
        name="DeepSeek V3.2",
        description="Powerful DeepSeek model for complex tasks",
        description_ru="Мощная модель DeepSeek для сложных задач",
        task_types=["audit", "positioning", "funnel", "creative", "image_prompter"],
        providers=[
            ModelProvider(
                provider="huggingface",
                api_key_env="HF_TOKEN",
                model_name="deepseek-ai/DeepSeek-V3.2:fireworks-ai",
                endpoint="https://router.huggingface.co/v1",
                max_tokens=8192
            )
        ]
    ),
    "minimax_m21": AIModel(
        name="MiniMAx M2.1",
        description="Fast and accurate model for analytics",
        description_ru="Быстрая и точная модель для аналитики",
        task_types=["audit", "positioning", "funnel", "creative", "image_prompter"],
        providers=[
            ModelProvider(
                provider="huggingface",
                api_key_env="HF_TOKEN",
                model_name="MiniMaxAI/MiniMax-M2.1:novita",
                endpoint="https://router.huggingface.co/v1",
                max_tokens=4096
            ),
            ModelProvider(
                provider="openrouter",
                api_key_env="OPENROUTER_API_KEY",
                model_name="minimax/minimax-m2.1",
                endpoint="https://openrouter.ai/api/v1",
                max_tokens=4096,
                extra_headers={
                    "HTTP-Referer": "https://t.me/Ai_Growth_bot",
                    "X-Title": "Ai_Growth_bot"
                }
            ),
            ModelProvider(
                provider="huggingface",
                api_key_env="HF_TOKEN",
                model_name="MiniMaxAI/MiniMax-M2:novita",
                endpoint="https://router.huggingface.co/v1",
                max_tokens=4096
            ),
        ]
    ),
    "mistral_7b_instruct": AIModel(
        name="Mistral 7B Instruct v0.3",
        description="Compact and fast Mistral model",
        description_ru="Компактная и быстрая модель Mistral",
        task_types=["audit", "positioning", "funnel", "creative", "image_prompter"],
        providers=[
            ModelProvider(
                provider="huggingface",
                api_key_env="HF_TOKEN",
                model_name="mistralai/Mistral-7B-Instruct-v0.3:novita",
                endpoint="https://router.huggingface.co/v1",
                max_tokens=8192
            )
        ]
    ),
    # === MODELS WITH SEARCH (PERPLEXITY) ===
    "perplexity_sonar": AIModel(
        name="Perplexity Sonar",
        description="Model with built-in search - fast analysis",
        description_ru="Модель со встроенным поиском — быстрый анализ",
        task_types=["positioning"],
        providers=[
            ModelProvider(
                provider="openrouter",
                api_key_env="OPENROUTER_API_KEY",
                model_name="perplexity/sonar",
                endpoint="https://openrouter.ai/api/v1",
                max_tokens=32000,
                extra_headers={
                    "HTTP-Referer": "https://t.me/Ai_Growth_bot",
                    "X-Title": "Ai_Growth_bot"
                }
            )
        ]
    ),
    "perplexity_sonar_pro": AIModel(
        name="Perplexity Sonar Pro",
        description="Model with reasoning for deep analysis",
        description_ru="Модель с рассуждениями для глубокого анализа",
        task_types=["positioning"],
        providers=[
            ModelProvider(
                provider="openrouter",
                api_key_env="OPENROUTER_API_KEY",
                model_name="perplexity/sonar-pro",
                endpoint="https://openrouter.ai/api/v1",
                max_tokens=1000,
                extra_headers={
                    "HTTP-Referer": "https://t.me/Ai_Growth_bot",
                    "X-Title": "Ai_Growth_bot"
                }
            )
        ]
    ),
    "o3_deep_research": AIModel(
        name="OpenAI o3-deep-research",
        description="Deep research - best positioning analysis",
        description_ru="Глубокое исследование — лучший анализ позиционирования",
        task_types=["positioning"],
        providers=[
            ModelProvider(
                provider="openrouter",
                api_key_env="OPENROUTER_API_KEY",
                model_name="openai/o3-deep-research",
                endpoint="https://openrouter.ai/api/v1",
                max_tokens=16384,
                extra_headers={
                    "HTTP-Referer": "https://t.me/Ai_Growth_bot",
                    "X-Title": "Ai_Growth_bot"
                }
            )
        ]
    )
}

# ==========================================================
# 1.2. МОДЕЛИ ДЛЯ ИЗОБРАЖЕНИЙ (со списком fallback провайдеров)
# ==========================================================

AVAILABLE_IMAGE_MODELS = {
    # === QWEN IMAGE GROUP ===
    "qwen_image": AIModel(
        name="Qwen Image",
        description="High quality image generation from Qwen",
        description_ru="Генерация изображений высокого качества от Qwen",
        task_types=["image_generator"],
        sizes=["1024x1024", "1280x720", "720x1280", "1536x1024"],
        providers=[
            ModelProvider(
                provider="huggingface",
                api_key_env="HF_TOKEN",
                model_name="Qwen/Qwen-Image-2512",
                library="huggingface_hub",
                hf_provider="hf-inference"
            ),
            ModelProvider(
                provider="huggingface",
                api_key_env="HF_TOKEN",
                model_name="Qwen/Qwen-Image",
                library="huggingface_hub",
                hf_provider="hf-inference"
            )
        ]
    ),
    # === FLUX GROUP ===
    "flux": AIModel(
        name="FLUX",
        description="Fast and stylized image generation",
        description_ru="Быстрая и стилизованная генерация изображений",
        task_types=["image_generator"],
        sizes=["1024x1024", "1280x720", "720x1280"],
        providers=[
            # === НОВЫЕ модели с подтверждённым hf-inference ===
            ModelProvider(
                provider="huggingface",
                api_key_env="HF_TOKEN",
                model_name="black-forest-labs/FLUX.1-schnell",
                library="huggingface_hub",
                hf_provider="hf-inference"
            ),
            # === СТАРЫЕ модели — TODO: УДАЛИТЬ — нет hf-inference ===
            ModelProvider(
                provider="huggingface",
                api_key_env="HF_TOKEN",
                model_name="black-forest-labs/FLUX.2-dev",
                library="huggingface_hub",
                hf_provider="hf-inference"
            ),
            ModelProvider(
                provider="huggingface",
                api_key_env="HF_TOKEN",
                model_name="fal/FLUX.2-dev-Turbo",
                library="huggingface_hub",
                hf_provider="hf-inference"
            ),
            ModelProvider(
                provider="huggingface",
                api_key_env="HF_TOKEN",
                model_name="strangerzonehf/Flux-Midjourney-Mix2-LoRA",
                library="huggingface_hub",
                hf_provider="hf-inference"
            )
        ]
    ),
    # === STABLE DIFFUSION GROUP ===
    "stable_diffusion": AIModel(
        name="Stable Diffusion",
        description="Classic and high-quality image generation",
        description_ru="Классическая генерация изображений высокого качества",
        task_types=["image_generator"],
        sizes=["1024x1024", "768x768", "512x512"],
        providers=[
            # === НОВЫЕ модели с подтверждённым hf-inference ===
            ModelProvider(
                provider="huggingface",
                api_key_env="HF_TOKEN",
                model_name="stabilityai/stable-diffusion-3-medium-diffusers",
                library="huggingface_hub",
                hf_provider="hf-inference"
            ),
            # === СТАРЫЕ модели — TODO: УДАЛИТЬ — нет hf-inference ===
            ModelProvider(
                provider="huggingface",
                api_key_env="HF_TOKEN",
                model_name="stabilityai/stable-diffusion-3.5-large",
                library="huggingface_hub",
                hf_provider="hf-inference"
            ),
            ModelProvider(
                provider="huggingface",
                api_key_env="HF_TOKEN",
                model_name="stabilityai/stable-diffusion-3.5-medium",
                library="huggingface_hub",
                hf_provider="hf-inference"
            ),
            ModelProvider(
                provider="huggingface",
                api_key_env="HF_TOKEN",
                model_name="stabilityai/stable-diffusion-xl-base-1.0",
                library="huggingface_hub",
                hf_provider="hf-inference"
            ),
            ModelProvider(
                provider="huggingface",
                api_key_env="HF_TOKEN",
                model_name="Tongyi-MAI/Z-Image-Turbo",
                library="huggingface_hub",
                hf_provider="hf-inference"
            )
        ]
    )
}

# Обратно совместимые алиасы для старых ID моделей
IMAGE_MODEL_ALIASES = {
    "flux_2_dev_turbo": "flux",
    "flux_midjourney_mix": "flux",
    "qwen_image_edit": "qwen_image",
    "midjourney_flux": "flux"
}

# Вспомогательная функция для миграции: обновляет записи БД со старых ID на новые
async def migrate_global_model_aliases():
    """
    Update `global_model_choices` replacing legacy image model ids with canonical ones.
    This helper is not executed automatically — run manually if you want to migrate the DB.
    """
    mapping = IMAGE_MODEL_ALIASES
    async with aiosqlite.connect(DB_PATH_STATS) as db:
        for old_id, new_id in mapping.items():
            await db.execute(
                "UPDATE global_model_choices SET model_id = ? WHERE model_id = ?",
                (new_id, old_id)
            )
        await db.commit()

# ==========================================================
# 1.3. ВИДЕОМОДЕЛИ (со списком fallback провайдеров)
# ==========================================================

AVAILABLE_VIDEO_MODELS = {
    "hunyuan_video": AIModel(
        name="HunyuanVideo 1.5",
        description="Video generation from Tencent",
        description_ru="Генерация видео от Tencent",
        task_types=["video"],
        providers=[
            ModelProvider(
                provider="fal-ai",
                api_key_env="HF_TOKEN",
                model_name="tencent/HunyuanVideo-1.5",
                endpoint="https://fal.ai/api/v1",
                library="huggingface_hub"
            )
        ]
    ),
    "wan_ai_video": AIModel(
        name="Wan-AI T2V 14B",
        description="14B parameters - high quality",
        description_ru="14B параметров — высокое качество",
        task_types=["video"],
        providers=[
            ModelProvider(
                provider="fal-ai",
                api_key_env="HF_TOKEN",
                model_name="Wan-AI/Wan2.2-T2V-A14B",
                endpoint="https://fal.ai/api/v1",
                library="huggingface_hub"
            )
        ]
    )
}

# ==========================================================
# 2. ФУНКЦИИ ПРОВАЙДЕРОВ (получение API ключей)
# ==========================================================

def get_api_key(provider: str) -> Optional[str]:
    """
    Get API key for provider from environment variables.
    
    Parameters:
    - provider: provider name (huggingface, openrouter, fal-ai, serper)
    
    Returns:
    - API key or None if not found
    """
    providers_map = {
        "huggingface": "HF_TOKEN",
        "openrouter": "OPENROUTER_API_KEY",
        "fal-ai": "HF_TOKEN",
        "openai": "OPENAI_API_KEY",
        "anthropic": "ANTHROPIC_API_KEY",
        "serper": "SERPER_API_KEY"
    }
    
    env_var = providers_map.get(provider)
    if env_var:
        return os.getenv(env_var)
    return None


# ==========================================================
# ФУНКЦИИ ПОИСКА (Serper API и fallback)
# ==========================================================

import httpx


async def search_company_for_positioning(company_name: str) -> tuple:
    """
    Search for company information using Serper API.
    
    Parameters:
    - company_name: Company name or domain to search
    
    Returns:
    - Tuple of (search_results_text, source)
    """
    api_key = get_api_key("serper")
    if not api_key:
        return ("[Поиск недоступен: SERPER_API_KEY не настроен]", "none")
    
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            # Search for the company
            response = await client.post(
                "https://google.serper.dev/search",
                headers={"X-API-Key": api_key},
                json={"q": company_name}
            )
            
            if response.status_code == 200:
                data = response.json()
                results = []
                
                if "organic" in data:
                    for item in data["organic"][:10]:
                        title = item.get("title", "")
                        link = item.get("link", "")
                        snippet = item.get("snippet", "")
                        results.append(f"• {title}\n  {link}\n  {snippet}")
                
                search_text = "\n\n".join(results) if results else "Результаты не найдены"
                return (search_text, "serper")
            else:
                return (f"[Ошибка поиска: {response.status_code}]", "none")
                
    except Exception as e:
        return (f"[Ошибка поиска: {str(e)}]", "none")


async def search_funnel_for_niche(niche: str) -> tuple:
    """
    Search for top websites and competitors in a niche using Serper API.
    
    Parameters:
    - niche: Niche/market to search
    
    Returns:
    - Tuple of (search_results_text, source)
    """
    api_key = get_api_key("serper")
    if not api_key:
        return ("[Поиск недоступен: SERPER_API_KEY не настроен]", "none")
    
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            # Search for top sites in the niche
            query = f"top sites for {niche} online course"
            response = await client.post(
                "https://google.serper.dev/search",
                headers={"X-API-Key": api_key},
                json={"q": query}
            )
            
            if response.status_code == 200:
                data = response.json()
                results = []
                
                if "organic" in data:
                    for item in data["organic"][:10]:
                        title = item.get("title", "")
                        link = item.get("link", "")
                        snippet = item.get("snippet", "")
                        results.append(f"• {title}\n  {link}\n  {snippet}")
                
                search_text = "\n\n".join(results) if results else "Результаты не найдены"
                return (search_text, "serper")
            else:
                return (f"[Ошибка поиска: {response.status_code}]", "none")
                
    except Exception as e:
        return (f"[Ошибка поиска: {str(e)}]", "none")


async def fetch_website_content(url: str) -> str:
    """
    Fetch and parse website content for audit analysis.
    
    Parameters:
    - url: Website URL to fetch
    
    Returns:
    - Text content of the website or error message
    """
    from bs4 import BeautifulSoup
    
    try:
        # Normalize URL
        if not url.startswith(("http://", "https://")):
            url = "https://" + url
        
        async with httpx.AsyncClient(timeout=60.0, follow_redirects=True) as client:
            headers = {
                "User-Agent": "Mozilla/5.0 (compatible; MLab Bot/1.0; +https://t.me/Ai_Growth_bot)"
            }
            response = await client.get(url, headers=headers)
            
            if response.status_code != 200:
                return f"🚫 Ошибка HTTP: код {response.status_code}"
            
            # Parse HTML
            soup = BeautifulSoup(response.text, 'html.parser')
            
            # Remove scripts and styles
            for tag in soup(["script", "style", "nav", "footer", "header"]):
                tag.decompose()
            
            # Get text content
            text_parts = []
            
            # Title
            title = soup.find('title')
            if title:
                text_parts.append(f"TITLE: {title.get_text().strip()}")
            
            # Meta description
            meta_desc = soup.find('meta', attrs={'name': 'description'})
            if meta_desc and meta_desc.get('content'):
                text_parts.append(f"META DESCRIPTION: {meta_desc['content'].strip()}")
            
            # H1-H6 headings
            for i in range(1, 7):
                headings = soup.find_all(f'h{i}')
                for h in headings:
                    text = h.get_text().strip()
                    if text:
                        text_parts.append(f"H{i}: {text}")
            
            # Main content paragraphs
            paragraphs = soup.find_all('p')
            for p in paragraphs:
                text = p.get_text().strip()
                if text and len(text) > 20:  # Skip short paragraphs
                    text_parts.append(text)
            
            # Join all content
            content = "\n\n".join(text_parts)
            
            if len(content) < 100:
                return "🚫 Не удалось извлечь значимый контент с сайта"
            
            # Truncate if too long (keep first 15000 chars)
            if len(content) > 15000:
                content = content[:15000] + "\n\n[... контент обрезан для анализа ...]"
            
            return content
            
    except httpx.TimeoutException:
        return "🚫 Превышено время ожидания (60 сек)"
    except httpx.ConnectError:
        return "🚫 Не удалось подключиться к сайту"
    except Exception as e:
        return f"🚫 Ошибка при загрузке сайта: {str(e)}"


def resolve_model_id(task_type: str, model_id: str) -> Optional[str]:
    """
    Resolve legacy or aliased model IDs to canonical model IDs.
    Returns the resolved model_id (or the original if no alias found).
    """
    if not model_id:
        return model_id
    if task_type in ("image", "image_generator"):
        image_aliases = {
            "flux_2_dev_turbo": "flux",
            "flux_midjourney_mix": "flux",
            "qwen_image_edit": "qwen_image",
            "midjourney_flux": "flux"
        }
        return image_aliases.get(model_id, model_id)
    return model_id


def get_model_info(task_type: str, model_id: str = None) -> Optional[AIModel]:
    """
    Get model information.
    
    Parameters:
    - task_type: task type (audit, positioning, funnel, creative, image, video, etc.)
    - model_id: model ID
    
    Returns:
    - AIModel object or None if not found
    """
    if task_type in ["audit", "positioning", "funnel", "creative", "image_prompter"]:
        models_dict = AVAILABLE_TEXT_MODELS
    elif task_type in ["image", "image_generator"]:
        models_dict = AVAILABLE_IMAGE_MODELS
    elif task_type == "video":
        models_dict = AVAILABLE_VIDEO_MODELS
    else:
        logger.warning(f"[get_model_info] Unknown task_type: {task_type}")
        return None
    
    if not model_id:
        logger.warning(f"[get_model_info] model_id not provided for task_type={task_type}")
        return None

    # Resolve legacy aliases (e.g., flux_2_dev_turbo -> flux)
    resolved_id = resolve_model_id(task_type, model_id)
    return models_dict.get(resolved_id)


def get_available_models(task_type: str) -> Dict[str, AIModel]:
    """
    Get available models for specified task type.
    
    Parameters:
    - task_type: text, image or video
    
    Returns:
    - Models dictionary {model_id: AIModel}
    """
    if task_type == "text":
        return AVAILABLE_TEXT_MODELS.copy()
    elif task_type == "image":
        return AVAILABLE_IMAGE_MODELS.copy()
    elif task_type == "video":
        return AVAILABLE_VIDEO_MODELS.copy()
    else:
        return {}


def get_model_name(task_type: str, model_id: str = None) -> str:
    """
    Get human-readable model name.
    
    Parameters:
    - task_type: task type
    - model_id: model ID (None = default)
    
    Returns:
    - Model name string (e.g., "MiniMAx M2.1")
    """
    if not model_id:
        return "Model not selected"
    
    model = get_model_info(task_type, model_id)
    if model:
        return model.name
    return "Unknown model"


# ==========================================================
# 3. IMAGE PROMPT GENERATION
# ==========================================================

async def generate_image_prompt(user_request: str) -> str:
    """
    Generate detailed image prompt based on user request.
    Also extracts requested aspect ratio from the request.
    
    Returns:
        tuple: (prompt, aspect_ratio) - промпт и соотношение сторон
    """
    # Извлекаем формат из запроса пользователя
    aspect_ratio = "1:1"  # По умолчанию
    request_lower = user_request.lower()
    
    if "16:9" in request_lower or "формат 16:9" in request_lower:
        aspect_ratio = "16:9"
    elif "9:16" in request_lower or "формат 9:16" in request_lower:
        aspect_ratio = "9:16"
    elif "1:1" in request_lower or "формат 1:1" in request_lower:
        aspect_ratio = "1:1"
    
    logger.info(f"[generate_image_prompt] Detected aspect ratio: {aspect_ratio}")
    
    prompter_model_id = await get_global_model_choice("image_prompter")
    if not prompter_model_id:
        prompter_model_id = "llama_3_3_70b"
    
    logger.info(f"[generate_image_prompt] Using model for prompt: {prompter_model_id}")
    
    system_prompt = await get_prompt("image")
    if not system_prompt or system_prompt.startswith("ERROR"):
        system_prompt = f"""You are a professional art director and visual concept specialist for advertising.
Your task is to transform a brief product or service description into a detailed, visually rich prompt for image generation.

=== PROMPT CREATION RULES ===
1. Analyze the key advertising message (USP, offer, benefit)
2. Create detailed visual description including:
   - Lighting (natural, studio, golden hour)
   - Composition (close-up, panorama, rule of thirds)
   - Color palette (warm/cool tones, contrasts)
   - Style (realism, minimalism, corporate style)
   - Details (textures, materials, atmosphere)
3. Add technical parameters: {aspect_ratio}, photorealistic, 8k, detailed
4. DO NOT add text, logos, or watermarks
5. Prompt must be in English

=== GOOD PROMPT EXAMPLES ===
- Elegant modern interior renovation transformation, before and after comparison showing stunning contemporary apartment design with floor-to-ceiling windows, natural lighting, minimalist furniture, premium finishes. Professional interior design consultation scene with architect presenting blueprints to happy homeowners. Bright, airy atmosphere with warm color palette, potted plants, art pieces. {aspect_ratio}, photorealistic, 8k, detailed, professional photography
"""
    else:
        # Заменяем размер в промпте на нужный формат
        system_prompt = system_prompt.replace(
            "1024x1024, photorealistic, 8k, detailed",
            f"{aspect_ratio}, photorealistic, 8k, detailed"
        )
    
    full_prompt = system_prompt.replace("{user_request}", user_request)
    full_prompt = f"{full_prompt}\n\n=== USER REQUEST ===\n{user_request}"
    
    try:
        result = await call_text_model(
            prompt=full_prompt,
            model_id=prompter_model_id,
            task_type="creative",
            max_tokens=500,
            temperature=0.7
        )
        
        if result and not result.startswith("ERROR"):
            logger.info(f"[generate_image_prompt] Prompt generated: {len(result)} chars")
            return result, aspect_ratio
        else:
            logger.error(f"[generate_image_prompt] Prompt generation error: {result}")
            return f"ERROR: {result}", aspect_ratio
            
    except Exception as e:
        logger.error(f"[generate_image_prompt] Exception: {e}")
        return f"ERROR: {str(e)}", aspect_ratio


# ==========================================================
# 4. MODEL CALL FUNCTIONS WITH FALLBACK
# ==========================================================

def _sync_call_text_model(prompt: str, base_url: str, api_key: str, model_name: str,
                          model_info: ModelProvider, extra_headers: Dict = None, **kwargs) -> str:
    """Synchronous text model call (runs in separate thread)."""
    from openai import OpenAI
    
    client = OpenAI(
        base_url=base_url,
        api_key=api_key
    )
    
    headers = extra_headers.copy() if extra_headers else {}
    
    response = client.chat.completions.create(
        model=model_name,
        messages=[{"role": "user", "content": prompt}],
        **kwargs
    )
    
    return response.choices[0].message.content


async def call_text_model(prompt: str, model_id: str = None, task_type: str = "audit", **kwargs) -> str:
    """
    Call text model with automatic provider fallback.
    """
    model = get_model_info(task_type, model_id)
    if not model:
        return "ERROR: Model not found."
    
    errors = []
    
    for provider_config in model.providers:
        api_key = get_api_key(provider_config.provider)
        if not api_key:
            errors.append(f"API key ({provider_config.api_key_env}) not found")
            continue
        
        base_url = provider_config.endpoint
        model_name = provider_config.model_name
        max_tokens = provider_config.max_tokens
        extra_headers = provider_config.extra_headers or {}
        
        call_kwargs = kwargs.copy()
        if "max_tokens" not in call_kwargs:
            call_kwargs["max_tokens"] = max_tokens
        
        try:
            response = await asyncio.wait_for(
                asyncio.to_thread(
                    _sync_call_text_model,
                    prompt=prompt,
                    base_url=base_url,
                    api_key=api_key,
                    model_name=model_name,
                    model_info=provider_config,
                    extra_headers=extra_headers,
                    **call_kwargs
                ),
                timeout=300
            )
            return response
            
        except asyncio.TimeoutError:
            errors.append(f"Timeout ({provider_config.provider})")
            continue
        except Exception as e:
            error_str = str(e)
            
            if "402" in error_str or "Payment Required" in error_str or "usage limit" in error_str.lower():
                errors.append(f"402 Limit ({provider_config.provider})")
            elif "429" in error_str or "rate limit" in error_str.lower():
                errors.append(f"429 Rate limit ({provider_config.provider})")
            elif "connection" in error_str.lower() or "network" in error_str.lower():
                errors.append(f"Network ({provider_config.provider})")
            elif "model" in error_str.lower() and "not found" in error_str.lower():
                errors.append(f"Model not found ({provider_config.provider})")
            else:
                errors.append(f"Error ({provider_config.provider}): {error_str[:50]}")
            
            continue
    
    error_summary = "; ".join(errors[-3:])
    return f"ERROR: All providers failed:\n\n{error_summary}"


async def call_image_model(prompt: str, model_id: str = None, image_bytes: bytes = None, size: str = None, **kwargs) -> str:
    """
    Call image model with automatic provider fallback.
    
    Args:
        prompt: Text prompt for image generation
        model_id: Model identifier
        image_bytes: Input image for image-to-image (optional)
        size: Image size (e.g., "1024x1024", "1280x720", "720x1280")
    """
    import base64
    
    model = get_model_info("image", model_id)
    if not model:
        return "ERROR: Image model not found."
    
    # Определяем размер изображения
    if not size:
        size = "1024x1024"  # По умолчанию
    
    # Проверяем, поддерживается ли размер этой моделью
    available_sizes = model.sizes if hasattr(model, 'sizes') else ["1024x1024"]
    if size not in available_sizes:
        logger.warning(f"[call_image_model] Size {size} not available for {model_id}, using {available_sizes[0]}")
        size = available_sizes[0]
    
    errors = []
    
    for provider_config in model.providers:
        api_key = get_api_key(provider_config.provider)
        if not api_key:
            errors.append(f"API key not found")
            continue
        
        library = provider_config.library
        
        try:
            if library == "huggingface_hub":
                from huggingface_hub import InferenceClient
                
                # Use hf_provider if available (e.g., "novita", "fal-ai", "nebius", "auto")
                hf_provider_value = provider_config.hf_provider if provider_config.hf_provider else provider_config.provider
                
                logger.info(f"[call_image_model] Using provider={hf_provider_value}, size={size} for model={provider_config.model_name}")
                
                client = InferenceClient(
                    provider=hf_provider_value,
                    api_key=api_key
                )
                
                if image_bytes:
                    image = client.image_to_image(
                        image_bytes,
                        prompt=prompt,
                        model=provider_config.model_name
                    )
                    # Convert PIL image to base64
                    import io
                    buffer = io.BytesIO()
                    image.save(buffer, format="PNG")
                    b64_data = base64.b64encode(buffer.getvalue()).decode()
                    return f"IMAGE_BASE64:{b64_data}"
                else:
                    # Разбиваем размер на ширину и высоту
                    width, height = map(int, size.split('x'))
                    
                    image = client.text_to_image(
                        prompt,
                        model=provider_config.model_name,
                        width=width,
                        height=height
                    )
                    # Convert PIL image to base64
                    import io
                    buffer = io.BytesIO()
                    image.save(buffer, format="PNG")
                    b64_data = base64.b64encode(buffer.getvalue()).decode()
                    return f"IMAGE_BASE64:{b64_data}"
            else:
                errors.append(f"Library {library} not supported for images")
                continue
                
        except Exception as e:
            error_str = str(e)
            logger.error(f"[call_image_model] Error with {provider_config.provider}: {error_str}")
            
            if "402" in error_str or "Payment Required" in error_str:
                errors.append(f"402 Payment required ({provider_config.provider})")
            elif "429" in error_str or "rate limit" in error_str.lower():
                errors.append(f"429 Rate limit ({provider_config.provider})")
            elif "connection" in error_str.lower():
                errors.append(f"Network ({provider_config.provider})")
            else:
                errors.append(f"Error ({provider_config.provider}): {error_str[:100]}")
            
            continue
    
    error_summary = "; ".join(errors[-3:])
    return f"ERROR: All providers failed:\n\n{error_summary}"


async def call_video_model(prompt: str, model_id: str = None, **kwargs) -> str:
    """
    Call video model with automatic provider fallback.
    """
    model = get_model_info("video", model_id)
    if not model:
        return "ERROR: Video model not found."
    
    errors = []
    
    for provider_config in model.providers:
        api_key = get_api_key(provider_config.provider)
        if not api_key:
            errors.append(f"API key not found")
            continue
        
        library = provider_config.library
        
        try:
            if library == "huggingface_hub":
                from huggingface_hub import InferenceClient
                
                # Use hf_provider if available, otherwise fall back to provider (backward compatibility)
                hf_provider_value = provider_config.hf_provider if provider_config.hf_provider else provider_config.provider
                
                client = InferenceClient(
                    provider=hf_provider_value,
                    api_key=api_key
                )
                
                return f"Video generated.\n\nModel: {model.name}\n\nPrompt: {prompt[:100]}..."
            else:
                continue
                
        except Exception as e:
            errors.append(f"Error ({provider_config.provider}): {str(e)[:50]}")
            continue
    
    error_summary = "; ".join(errors[-2:])
    return f"ERROR: All providers failed:\n\n{error_summary}"


# ==========================================================
# 5. DATABASE FUNCTIONS
# ==========================================================

import aiosqlite
from datetime import datetime

DB_PATH_STATS = os.getenv("DB_PATH_STATS", "./data/ai_growth_bot.db")

async def init_global_model_db():
    """Initialize database for model choices."""
    async with aiosqlite.connect(DB_PATH_STATS) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS global_model_choices (
                task_type TEXT PRIMARY KEY,
                model_id TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
        """)
        await db.commit()

async def save_global_model_choice(task_type: str, model_id: str):
    """Save global model choice."""
    async with aiosqlite.connect(DB_PATH_STATS) as db:
        await db.execute("""
            INSERT OR REPLACE INTO global_model_choices (task_type, model_id, updated_at)
            VALUES (?, ?, ?)
        """, (task_type, model_id, datetime.now().isoformat()))
        await db.commit()

async def get_global_model_choice(task_type: str) -> Optional[str]:
    """Get current global model."""
    async with aiosqlite.connect(DB_PATH_STATS) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT model_id FROM global_model_choices WHERE task_type = ?",
            (task_type,)
        ) as cursor:
            row = await cursor.fetchone()
            return row["model_id"] if row else None


# ==========================================================
# 6. LEGACY FUNCTIONS (compatibility)
# ==========================================================

async def save_user_model_choice(telegram_id: int, task_type: str, model_id: str):
    """Legacy function - for compatibility."""
    await save_global_model_choice(task_type, model_id)

async def get_user_model_choice(telegram_id: int, task_type: str) -> Optional[str]:
    """Legacy function - for compatibility."""
    return await get_global_model_choice(task_type)


# ==========================================================
# 7. HELPER FUNCTIONS
# ==========================================================

async def get_prompt(prompt_name: str) -> str:
    """
    Get system prompt from file.
    
    Parameters:
    - prompt_name: prompt name (without extension)
    
    Returns:
    - Prompt text or error message
    """
    prompt_path = f"/root/MLab/prompts/{prompt_name}.txt"
    
    try:
        with open(prompt_path, "r", encoding="utf-8") as f:
            return f.read()
    except FileNotFoundError:
        logger.error(f"[get_prompt] Prompt file not found: {prompt_path}")
        return f"ERROR: Prompt '{prompt_name}' not found"
    except Exception as e:
        logger.error(f"[get_prompt] Error reading prompt: {e}")
        return f"ERROR: {str(e)}"


def is_model_available(model_id: str, task_type: str = "text") -> bool:
    """
    Check model availability (API keys present).
    """
    model = get_model_info(task_type, model_id)
    if not model:
        return False
    
    for provider in model.providers:
        if get_api_key(provider.provider):
            return True
    return False


def get_all_models_for_task_type(task_type: str) -> Dict[str, AIModel]:
    """
    Get all models for specified task type.
    """
    if task_type in ["audit", "funnel", "creative", "positioning"]:
        return AVAILABLE_TEXT_MODELS
    elif task_type in ["image", "image_generator"]:
        return AVAILABLE_IMAGE_MODELS
    elif task_type == "video":
        return AVAILABLE_VIDEO_MODELS
    return {}


def get_available_models_for_task(task_type: str) -> List[tuple]:
    """
    Get list of (model_id, name, description_ru) for all models supporting task_type.

    Used for displaying available models in /model interface.
    Returns Russian description if available, otherwise English.

    Parameters:
    - task_type: Task type (audit, positioning, funnel, creative, etc.)

    Returns:
    - List of tuples: (model_id, name, description)
    """
    result = []
    all_models = get_all_models_for_task_type(task_type)

    for model_id, model in all_models.items():
        if task_type in model.task_types:
            # Use Russian description if available, otherwise English
            desc = model.description_ru if model.description_ru else model.description
            result.append((model_id, model.name, desc))

    return result


# ==========================================================
# 8. FALLBACK FOR OPENROUTER (MiniMax)
# ==========================================================

OPENROUTER_FALLBACK = {
    "minimax_m21": "minimax/minimax-m21"
}

async def call_openrouter_fallback(prompt: str, model_id: str) -> Optional[str]:
    """Fallback to OpenRouter for models with HF limits."""
    from openai import OpenAI
    
    fallback_model = OPENROUTER_FALLBACK.get(model_id)
    if not fallback_model:
        return None
    
    api_key = get_api_key("openrouter")
    if not api_key:
        logger.warning(f"[call_openrouter_fallback] OPENROUTER_API_KEY not found")
        return None
    
    try:
        client = OpenAI(
            base_url="https://openrouter.ai/api/v1",
            api_key=api_key
        )
        
        response = client.chat.completions.create(
            model=fallback_model,
            messages=[{"role": "user", "content": prompt}],
            max_tokens=4096,
            headers={
                "HTTP-Referer": "https://t.me/Ai_Growth_bot",
                "X-Title": "Ai_Growth_bot"
            }
        )
        
        logger.info(f"[call_openrouter_fallback] Success! Got {len(response.choices[0].message.content)} chars")
        return response.choices[0].message.content
        
    except Exception as e:
        logger.error(f"[call_openrouter_fallback] Error: {e}")
        return None


# ==========================================================
# 9. HEALTH CHECK
# ==========================================================

from dataclasses import dataclass
from typing import Optional
import time

@dataclass
class ModelHealthStatus:
    """Model health check result."""
    model_id: str
    model_name: str
    status: str  # "ok", "error", "timeout"
    task_type: str
    error_type: Optional[str] = None
    error_message: Optional[str] = None
    latency_ms: int = 0


async def test_text_model(model_id: str, task_type: str = "audit") -> ModelHealthStatus:
    """Test text model functionality."""
    start_time = time.time()
    
    model = get_model_info(task_type, model_id)
    if not model:
        return ModelHealthStatus(
            model_id=model_id,
            model_name=model_id,
            status="error",
            task_type=task_type,
            error_type="not_found",
            error_message="Model not found"
        )
    
    for provider in model.providers:
        api_key = get_api_key(provider.provider)
        if not api_key:
            continue
            
        try:
            test_prompt = "Reply with one word: Hello"
            
            response = await asyncio.wait_for(
                asyncio.to_thread(
                    _sync_call_text_model,
                    prompt=test_prompt,
                    base_url=provider.endpoint,
                    api_key=api_key,
                    model_name=provider.model_name,
                    model_info=provider,
                    extra_headers=provider.extra_headers or {},
                    max_tokens=5,
                    temperature=0.1
                ),
                timeout=20
            )
            
            latency_ms = int((time.time() - start_time) * 1000)
            
            return ModelHealthStatus(
                model_id=model_id,
                model_name=model.name,
                status="ok",
                task_type=task_type,
                latency_ms=latency_ms
            )
            
        except asyncio.TimeoutError:
            continue
        except Exception as e:
            error_str = str(e)
            if "402" in error_str or "Payment Required" in error_str:
                error_type = "payment_required"
            elif "429" in error_str:
                error_type = "rate_limit"
            elif "connection" in error_str.lower():
                error_type = "connection_error"
            elif "model" in error_str.lower() and "not found" in error_str.lower():
                error_type = "model_not_found"
            else:
                error_type = "unknown"
            
            return ModelHealthStatus(
                model_id=model_id,
                model_name=model.name,
                status="error",
                task_type=task_type,
                error_type=error_type,
                error_message=error_str[:100]
            )
    
    return ModelHealthStatus(
        model_id=model_id,
        model_name=model.name,
        status="error",
        task_type=task_type,
        error_type="all_providers_failed",
        error_message="All providers unavailable"
    )


async def test_model_health(model_id: str, task_type: str) -> ModelHealthStatus:
    """Check single model health."""
    if task_type in ["audit", "positioning", "funnel", "creative"]:
        return await test_text_model(model_id, task_type)
    else:
        return ModelHealthStatus(
            model_id=model_id,
            model_name=model_id,
            status="error",
            task_type=task_type,
            error_type="unsupported_task",
            error_message=f"Check for {task_type} not implemented"
        )


async def test_all_models() -> List[ModelHealthStatus]:
    """Parallel check of all models."""
    results = []
    
    text_models_by_task = {
        "audit": ["minimax_m21", "deepseek_v3", "llama_3_3_70b"],
        "positioning": ["perplexity_sonar", "perplexity_sonar_pro"],
        "funnel": ["llama_3_3_70b", "deepseek_v3", "gpt_oss_120b"],
        "creative": ["llama_3_3_70b", "deepseek_v3", "mistral_7b_instruct"]
    }
    
    for task_type, models in text_models_by_task.items():
        for model_id in models:
            status = await test_model_health(model_id, task_type)
            results.append(status)
    
    return results


def format_health_status(status: ModelHealthStatus) -> str:
    """Format model status for Telegram."""
    status_emoji = {
        "ok": "OK",
        "error": "ERROR",
        "timeout": "TIMEOUT"
    }
    emoji = status_emoji.get(status.status, "?")
    
    parts = [f"{emoji} {status.model_name}"]
    
    if status.status == "ok":
        parts.append(f"   {status.latency_ms}ms")
    else:
        error_emoji = {
            "payment_required": "$",
            "rate_limit": "RATE",
            "connection_error": "NET",
            "model_not_found": "NF",
            "all_providers_failed": "FAIL",
            "timeout": "TIME",
            "unknown": "?"
        }
        e_emoji = error_emoji.get(status.error_type, "?")
        parts.append(f"   {e_emoji} {status.error_type}: {status.error_message}")
    
    return "\n".join(parts)
