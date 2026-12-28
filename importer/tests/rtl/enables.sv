// Registers that load in parts, through shared logic or under nested conditions.
module enables (
    input  logic        clk, rst_n, en, en2, s,
    input  logic [3:0]  we,
    input  logic [1:0]  op, wa, ra,
    input  logic [31:0] d,
    input  logic [7:0]  a, b,
    output logic [31:0] bytes,
    output logic [7:0]  diamond, either, table_, copied
);
    logic [7:0] m [4];
    always_ff @(posedge clk or negedge rst_n)
        if (!rst_n) begin
            bytes <= '0; diamond <= '0; either <= '0; table_ <= '0;
            for (int i = 0; i < 4; i++) m[i] <= 8'(i);
        end else begin
            for (int i = 0; i < 4; i++) if (we[i]) bytes[8*i +: 8] <= d[8*i +: 8];
            if (en) begin if (en2) diamond <= a; end else if (s) diamond <= b;
            if (en) either <= a;
            if (en2) either[3:0] <= either[7:4];
            case (op)
                2'd0: table_ <= a;
                2'd1: table_ <= b;
                2'd2: table_ <= table_;
                2'd3: if (s) table_ <= a ^ b;
            endcase
            m[wa] <= s ? a : m[ra];
        end
    assign copied = m[ra];
endmodule
