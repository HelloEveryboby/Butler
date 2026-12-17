CC = gcc
CFLAGS = -Wall -Wextra -I./include -g -DBCLI_NO_STANDALONE_MAIN
LDFLAGS =

SRC_DIR = src
OBJ_DIR = obj
BIN_DIR = .

SRCS = $(wildcard $(SRC_DIR)/*.c)
OBJS = $(SRCS:$(SRC_DIR)/%.c=$(OBJ_DIR)/%.o)
TARGET = butler-c

# 默认构建合并 CLI（butler_repl.c 提供 main，controller 的独立入口被宏关掉）
# 单独构建串口控制器: make clean && make CFLAGS="-Wall -Wextra -I./include -g"

$(BIN_DIR)/$(TARGET): $(OBJS)
	$(CC) $(OBJS) -o $@ $(LDFLAGS)

$(OBJ_DIR)/%.o: $(SRC_DIR)/%.c
	@mkdir -p $(OBJ_DIR)
	$(CC) $(CFLAGS) -c $< -o $@

clean:
	rm -rf $(OBJ_DIR) $(TARGET)

.PHONY: all clean
