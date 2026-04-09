from enum import Enum
import sqlite3
from typing import Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field


# 定义数据库文件名。
# SQLite 会把数据保存在这个本地文件里，如果文件不存在会自动创建。
DATABASE_NAME = "mylog.db"


# 创建 FastAPI 应用实例。
# 这个对象就是整个后端服务的入口，后面的接口都会注册到这里。
app = FastAPI(title="MyLog 文娱打卡空间 API")


# 配置 CORS 跨域中间件。
# 因为你之后会用 HTML/JS 前端直接调用接口，所以这里允许所有来源访问。
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# 定义分类枚举。
# 这样可以限制 category 只能填写：电影、动漫、小说，避免传入无效数据。
class CategoryEnum(str, Enum):
    movie = "电影"
    anime = "动漫"
    novel = "小说"


# 定义“新增/修改记录”时使用的数据模型。
# title、category、rating 是必填；review 是可选。
class MediaLogCreate(BaseModel):
    title: str = Field(..., min_length=1, description="作品名称")
    category: CategoryEnum = Field(..., description="分类")
    rating: float = Field(..., ge=1.0, le=5.0, description="评分，范围 1.0 到 5.0")
    review: Optional[str] = Field(default=None, description="观后感")


# 定义接口返回给前端的数据模型。
# 这个模型比新增模型多了 id 和 created_at，因为数据库里会自动生成这两个字段。
class MediaLogResponse(MediaLogCreate):
    id: int
    created_at: str


# 这个函数专门负责获取数据库连接。
# 每次操作数据库时都调用它，能让代码更清晰，也方便统一配置。
def get_connection() -> sqlite3.Connection:
    connection = sqlite3.connect(DATABASE_NAME)

    # 把查询结果设置成“像字典一样可按字段名访问”的格式。
    # 这样后面写 row["title"] 会比 row[1] 更容易理解。
    connection.row_factory = sqlite3.Row
    return connection


# 这个函数在程序启动时执行，用来自动创建数据表。
# 如果数据库文件或表不存在，就创建；如果已经存在，就不会重复创建。
def init_db() -> None:
    connection = get_connection()
    cursor = connection.cursor()

    # 创建 media_logs 表。
    # id 为主键自增，created_at 默认使用 SQLite 当前时间自动生成。
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS media_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            category TEXT NOT NULL,
            rating REAL NOT NULL,
            review TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )

    # 提交事务，确保建表操作真正写入数据库文件。
    connection.commit()

    # 用完数据库连接后及时关闭，释放资源。
    connection.close()


# 使用 FastAPI 的启动事件。
# 当你运行 main.py 时，应用会先自动执行这个函数，确保数据库和数据表已经准备好。
@app.on_event("startup")
def on_startup() -> None:
    init_db()


# 这个辅助函数负责把数据库查询出来的一行数据，转换成接口返回的标准格式。
# 这样可以避免在多个接口里重复写同样的字段映射代码。
def row_to_log(row: sqlite3.Row) -> MediaLogResponse:
    return MediaLogResponse(
        id=row["id"],
        title=row["title"],
        category=row["category"],
        rating=row["rating"],
        review=row["review"],
        created_at=row["created_at"],
    )


# 创建一条新的打卡记录。
# 前端把标题、分类、评分、观后感传过来后，这里会写入数据库并返回新记录。
@app.post("/logs/", response_model=MediaLogResponse)
def create_log(log: MediaLogCreate) -> MediaLogResponse:
    connection = get_connection()
    cursor = connection.cursor()

    # 执行插入语句，把用户提交的数据保存到 media_logs 表中。
    cursor.execute(
        """
        INSERT INTO media_logs (title, category, rating, review)
        VALUES (?, ?, ?, ?)
        """,
        (log.title, log.category.value, log.rating, log.review),
    )

    # 提交事务，真正保存新增的数据。
    connection.commit()

    # lastrowid 表示刚刚插入的那条记录的 id，方便我们马上再查回来返回给前端。
    new_log_id = cursor.lastrowid

    # 查询刚创建的这条记录，拿到完整信息（包括 id 和 created_at）。
    cursor.execute("SELECT * FROM media_logs WHERE id = ?", (new_log_id,))
    row = cursor.fetchone()
    connection.close()

    return row_to_log(row)


# 获取所有打卡记录。
# 如果前端传了 category 查询参数，就只返回对应分类；不传就返回全部数据。
@app.get("/logs/", response_model=list[MediaLogResponse])
def get_logs(category: Optional[CategoryEnum] = Query(default=None, description="按分类筛选")) -> list[MediaLogResponse]:
    connection = get_connection()
    cursor = connection.cursor()

    # 根据是否有 category 参数，决定执行“查询全部”还是“按分类查询”。
    if category is None:
        cursor.execute("SELECT * FROM media_logs ORDER BY id DESC")
    else:
        cursor.execute(
            "SELECT * FROM media_logs WHERE category = ? ORDER BY id DESC",
            (category.value,),
        )

    rows = cursor.fetchall()
    connection.close()

    return [row_to_log(row) for row in rows]


# 获取某一条具体记录的详情。
# 如果数据库里找不到这个 id，对前端返回 404 错误。
@app.get("/logs/{log_id}", response_model=MediaLogResponse)
def get_log(log_id: int) -> MediaLogResponse:
    connection = get_connection()
    cursor = connection.cursor()

    # 按 id 查询单条记录。
    cursor.execute("SELECT * FROM media_logs WHERE id = ?", (log_id,))
    row = cursor.fetchone()
    connection.close()

    # 如果没有查到数据，说明这条记录不存在。
    if row is None:
        raise HTTPException(status_code=404, detail="记录不存在")

    return row_to_log(row)


# 修改某一条已有记录。
# 这里会先检查记录是否存在，存在才更新；不存在就返回 404。
@app.put("/logs/{log_id}", response_model=MediaLogResponse)
def update_log(log_id: int, log: MediaLogCreate) -> MediaLogResponse:
    connection = get_connection()
    cursor = connection.cursor()

    # 先查询一下目标记录是否存在，避免更新一个不存在的 id。
    cursor.execute("SELECT * FROM media_logs WHERE id = ?", (log_id,))
    existing_row = cursor.fetchone()

    if existing_row is None:
        connection.close()
        raise HTTPException(status_code=404, detail="记录不存在")

    # 更新指定记录的 title、category、rating、review 字段。
    cursor.execute(
        """
        UPDATE media_logs
        SET title = ?, category = ?, rating = ?, review = ?
        WHERE id = ?
        """,
        (log.title, log.category.value, log.rating, log.review, log_id),
    )
    connection.commit()

    # 更新完成后再次查询，把最新数据返回给前端。
    cursor.execute("SELECT * FROM media_logs WHERE id = ?", (log_id,))
    updated_row = cursor.fetchone()
    connection.close()

    return row_to_log(updated_row)


# 删除某一条记录。
# 删除成功后返回一段简单提示，告诉前端本次删除操作已完成。
@app.delete("/logs/{log_id}")
def delete_log(log_id: int) -> dict:
    connection = get_connection()
    cursor = connection.cursor()

    # 先检查记录是否存在，避免删除一个不存在的 id。
    cursor.execute("SELECT * FROM media_logs WHERE id = ?", (log_id,))
    row = cursor.fetchone()

    if row is None:
        connection.close()
        raise HTTPException(status_code=404, detail="记录不存在")

    # 按 id 删除目标记录。
    cursor.execute("DELETE FROM media_logs WHERE id = ?", (log_id,))
    connection.commit()
    connection.close()

    return {"message": "删除成功"}


# 这个判断的意思是：只有当你直接运行 `python main.py` 时，才启动开发服务器。
# 如果这个文件被别的文件导入，就不会重复启动服务。
if __name__ == "__main__":
    import uvicorn

    # 启动 FastAPI 服务。
    # host 设置为 0.0.0.0 表示允许局域网访问；port=8000 是常见的开发端口。
    uvicorn.run(app, host="0.0.0.0", port=8000)
